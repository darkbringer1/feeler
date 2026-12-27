"""PPO trainer for the feeler UI exploratory bug-hunter."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

from feeler.env import FEATURE_DIM, PlaywrightUIEnv
from feeler.policy import CandidateScorerPolicy


def compute_gae(
    rewards: np.ndarray,
    values: np.ndarray,
    dones: np.ndarray,
    gamma: float = 0.98,
    lam: float = 0.95,
) -> tuple[np.ndarray, np.ndarray]:
    n = len(rewards)
    advantages = np.zeros(n, dtype=np.float32)
    last_adv = 0.0
    for t in reversed(range(n)):
        next_non_terminal = 0.0 if dones[t] else 1.0
        next_val = 0.0 if (t == n - 1 or dones[t]) else values[t + 1]
        delta = rewards[t] + gamma * next_val * next_non_terminal - values[t]
        last_adv = delta + gamma * lam * next_non_terminal * last_adv
        advantages[t] = last_adv
    returns = advantages + values
    return advantages, returns


def train(
    app_name: str = "shop",
    episodes: int = 120,
    steps_per_episode: int = 60,
    batch_episodes: int = 6,
    ppo_epochs: int = 4,
    minibatch_size: int = 64,
    lr: float = 3e-4,
    clip_eps: float = 0.2,
    ent_coef: float = 0.025,
    vf_coef: float = 0.5,
    seed: int = 42,
    save_path: Path = Path("checkpoints/feeler_ppo.pt"),
) -> CandidateScorerPolicy:
    torch.manual_seed(seed)
    np.random.seed(seed)

    # Small candidate-scoring policy (~50K params) trains fastest on CPU with zero MPS dispatch overhead.
    device = torch.device("cpu")
    policy = CandidateScorerPolicy(feature_dim=FEATURE_DIM).to(device)
    optimizer = torch.optim.Adam(policy.parameters(), lr=lr)

    env = PlaywrightUIEnv(app_name=app_name, max_steps=steps_per_episode, seed=seed * 1000)
    save_path.parent.mkdir(parents=True, exist_ok=True)

    param_count = sum(p.numel() for p in policy.parameters())
    print(f"[feeler] training PPO on '{app_name}' | params={param_count:,} | episodes={episodes} x {steps_per_episode} steps")

    t0 = time.time()
    recent_rewards: list[float] = []
    recent_states: list[int] = []
    recent_failures: list[int] = []
    recent_seeded: list[int] = []

    buf_obs: list[np.ndarray] = []
    buf_mask: list[np.ndarray] = []
    buf_act: list[int] = []
    buf_logp: list[float] = []
    buf_val: list[float] = []
    buf_rew: list[float] = []
    buf_done: list[bool] = []

    try:
        for ep in range(1, episodes + 1):
            obs, mask = env.reset()
            ep_reward = 0.0
            last_info = None

            for _ in range(steps_per_episode):
                obs_t = torch.from_numpy(obs).to(device)
                mask_t = torch.from_numpy(mask).to(device)
                act, logp, val = policy.act(obs_t, mask_t, deterministic=False)

                next_obs, next_mask, rew, done, info = env.step(act)
                buf_obs.append(obs)
                buf_mask.append(mask)
                buf_act.append(act)
                buf_logp.append(logp)
                buf_val.append(val)
                buf_rew.append(rew)
                buf_done.append(done)

                ep_reward += rew
                obs, mask = next_obs, next_mask
                last_info = info
                if done:
                    break

            assert last_info is not None
            recent_rewards.append(ep_reward)
            recent_states.append(last_info.total_unique_states)
            recent_failures.append(last_info.total_unique_failures)
            recent_seeded.append(len(last_info.seeded_bugs_hit))

            if ep % batch_episodes == 0 or ep == episodes:
                obs_arr = torch.from_numpy(np.stack(buf_obs)).to(device)
                mask_arr = torch.from_numpy(np.stack(buf_mask)).to(device)
                act_arr = torch.tensor(buf_act, dtype=torch.long, device=device)
                old_logp_arr = torch.tensor(buf_logp, dtype=torch.float32, device=device)
                val_np = np.array(buf_val, dtype=np.float32)
                rew_np = np.array(buf_rew, dtype=np.float32)
                done_np = np.array(buf_done, dtype=np.bool_)

                adv_np, ret_np = compute_gae(rew_np, val_np, done_np)
                adv_t = torch.from_numpy(adv_np).to(device)
                adv_t = (adv_t - adv_t.mean()) / (adv_t.std() + 1e-8)
                ret_t = torch.from_numpy(ret_np).to(device)

                n_samples = len(buf_obs)
                last_ent = 0.0
                for _ in range(ppo_epochs):
                    perm = torch.randperm(n_samples, device=device)
                    for start in range(0, n_samples, minibatch_size):
                        idx = perm[start : start + minibatch_size]
                        new_logp, entropy, new_val = policy.evaluate_actions(
                            obs_arr[idx], mask_arr[idx], act_arr[idx]
                        )
                        ratio = (new_logp - old_logp_arr[idx]).exp()
                        surr1 = ratio * adv_t[idx]
                        surr2 = ratio.clamp(1.0 - clip_eps, 1.0 + clip_eps) * adv_t[idx]
                        policy_loss = -torch.min(surr1, surr2).mean()
                        value_loss = nn.functional.mse_loss(new_val, ret_t[idx])
                        ent_mean = entropy.mean()
                        loss = policy_loss + vf_coef * value_loss - ent_coef * ent_mean

                        optimizer.zero_grad()
                        loss.backward()
                        nn.utils.clip_grad_norm_(policy.parameters(), 0.5)
                        optimizer.step()
                        last_ent = float(ent_mean.item())

                buf_obs.clear()
                buf_mask.clear()
                buf_act.clear()
                buf_logp.clear()
                buf_val.clear()
                buf_rew.clear()
                buf_done.clear()

                elapsed = time.time() - t0
                win = batch_episodes
                print(
                    f"ep {ep:3d}/{episodes} | "
                    f"rew={np.mean(recent_rewards[-win:]):6.2f} | "
                    f"states={np.mean(recent_states[-win:]):4.1f} | "
                    f"failures={np.mean(recent_failures[-win:]):4.1f} | "
                    f"seeded={np.mean(recent_seeded[-win:]):4.2f} | "
                    f"ent={last_ent:.2f} | {elapsed:5.1f}s"
                )

        torch.save(
            {
                "state_dict": policy.state_dict(),
                "feature_dim": FEATURE_DIM,
                "trained_app": app_name,
                "episodes": episodes,
            },
            save_path,
        )
        print(f"[feeler] saved checkpoint -> {save_path} ({save_path.stat().st_size / 1024:.1f} KB)")
    finally:
        env.close()

    return policy


def main() -> None:
    parser = argparse.ArgumentParser(description="Train feeler PPO UI explorer")
    parser.add_argument("--app", default="shop", help="App name under apps/ (default: shop)")
    parser.add_argument("--episodes", type=int, default=120)
    parser.add_argument("--steps", type=int, default=60)
    parser.add_argument("--batch-episodes", type=int, default=6)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--save", type=Path, default=Path("checkpoints/feeler_ppo.pt"))
    args = parser.parse_args()

    train(
        app_name=args.app,
        episodes=args.episodes,
        steps_per_episode=args.steps,
        batch_episodes=args.batch_episodes,
        lr=args.lr,
        seed=args.seed,
        save_path=args.save,
    )


if __name__ == "__main__":
    main()
