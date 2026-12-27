"""Candidate-scoring pointer actor-critic policy for variable-size UI element lists."""

from __future__ import annotations

from pathlib import Path

import torch
import torch.nn as nn
from torch.distributions import Categorical

from feeler.env import FEATURE_DIM


def default_checkpoint_path() -> Path | None:
    """Resolve the default pretrained policy checkpoint (local override first, then bundled 205 KB weights)."""
    local = Path("checkpoints/feeler_proc_ppo.pt")
    if local.exists():
        return local
    bundled = Path(__file__).resolve().parent / "weights" / "feeler_v2.pt"
    if bundled.exists():
        return bundled
    return None


class CandidateScorerPolicy(nn.Module):
    """Scores every interactive element on the current screen using self-attention over element features."""

    def __init__(self, feature_dim: int = FEATURE_DIM, hidden_dim: int = 64, num_heads: int = 4) -> None:
        super().__init__()
        self.feature_dim = feature_dim
        self.hidden_dim = hidden_dim

        self.elem_encoder = nn.Sequential(
            nn.Linear(feature_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.GELU(),
        )
        self.attn = nn.TransformerEncoderLayer(
            d_model=hidden_dim,
            nhead=num_heads,
            dim_feedforward=hidden_dim * 2,
            dropout=0.0,
            activation="gelu",
            batch_first=True,
            norm_first=True,
        )
        self.actor_head = nn.Sequential(
            nn.Linear(hidden_dim, hidden_dim // 2),
            nn.GELU(),
            nn.Linear(hidden_dim // 2, 1),
        )
        self.critic_head = nn.Sequential(
            nn.Linear(hidden_dim * 2, hidden_dim),
            nn.GELU(),
            nn.Linear(hidden_dim, 1),
        )

    def forward(self, obs: torch.Tensor, mask: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        """
        Args:
            obs: (B, N, F) float tensor of element features.
            mask: (B, N) bool tensor where True indicates a valid clickable element.
        Returns:
            logits: (B, N) masked action logits (-1e9 on invalid slots).
            values: (B,) state value estimates.
        """
        h = self.elem_encoder(obs)
        # Transformer expects True for positions to IGNORE.
        h = self.attn(h, src_key_padding_mask=~mask)

        logits = self.actor_head(h).squeeze(-1)
        logits = logits.masked_fill(~mask, -1e9)

        mask_f = mask.unsqueeze(-1).float()
        denom = mask_f.sum(dim=1).clamp(min=1.0)
        mean_pool = (h * mask_f).sum(dim=1) / denom
        max_pool = h.masked_fill(~mask.unsqueeze(-1), -1e9).max(dim=1).values
        pooled = torch.cat([mean_pool, max_pool], dim=-1)
        values = self.critic_head(pooled).squeeze(-1)
        return logits, values

    @torch.no_grad()
    def act(
        self,
        obs: torch.Tensor,
        mask: torch.Tensor,
        deterministic: bool = False,
        temperature: float = 1.0,
    ) -> tuple[int, float, float]:
        logits, values = self.forward(obs.unsqueeze(0), mask.unsqueeze(0))
        row_logits = logits.squeeze(0)
        if deterministic:
            action = int(row_logits.argmax().item())
            dist = Categorical(logits=row_logits)
        else:
            scaled = row_logits / max(temperature, 1e-4)
            scaled = scaled.masked_fill(~mask, -1e9)
            dist = Categorical(logits=scaled)
            action = int(dist.sample().item())
        log_prob = float(dist.log_prob(torch.tensor(action, device=obs.device)).item())
        value = float(values.squeeze(0).item())
        return action, log_prob, value

    def evaluate_actions(
        self, obs: torch.Tensor, mask: torch.Tensor, actions: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        logits, values = self.forward(obs, mask)
        dist = Categorical(logits=logits)
        log_probs = dist.log_prob(actions)
        entropy = dist.entropy()
        return log_probs, entropy, values
