"""Head-to-head benchmark: Random Monkey vs Least-Clicked Heuristic vs Trained Rattle PPO."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import torch

from rattle.env import FEATURE_DIM, PlaywrightUIEnv
from rattle.policy import CandidateScorerPolicy


@dataclass
class EvalSummary:
    agent_name: str
    app_name: str
    mean_reward: float
    mean_states: float
    mean_failures: float
    mean_seeded_bugs: float
    dead_step_rate: float
    all_bugs_found: set[str]


def _make_random_agent(rng: np.random.Generator) -> Callable[[PlaywrightUIEnv, np.ndarray, np.ndarray], int]:
    def act(env: PlaywrightUIEnv, obs: np.ndarray, mask: np.ndarray) -> int:
        valid = np.flatnonzero(mask)
        return int(rng.choice(valid))

    return act


def _make_least_clicked_agent(rng: np.random.Generator) -> Callable[[PlaywrightUIEnv, np.ndarray, np.ndarray], int]:
    def act(env: PlaywrightUIEnv, obs: np.ndarray, mask: np.ndarray) -> int:
        counts = np.array(env.element_click_counts(), dtype=np.int32)
        min_c = counts.min()
        tied = np.flatnonzero(counts == min_c)
        return int(rng.choice(tied))

    return act


def _make_ppo_agent(
    policy: CandidateScorerPolicy, deterministic: bool = False, temperature: float = 1.0
) -> Callable[[PlaywrightUIEnv, np.ndarray, np.ndarray], int]:
    def act(env: PlaywrightUIEnv, obs: np.ndarray, mask: np.ndarray) -> int:
        action, _, _ = policy.act(
            torch.from_numpy(obs),
            torch.from_numpy(mask),
            deterministic=deterministic,
            temperature=temperature,
        )
        return action

    return act


def evaluate_agent(
    agent_name: str,
    agent_fn: Callable[[PlaywrightUIEnv, np.ndarray, np.ndarray], int],
    app_name: str,
    episodes: int,
    steps: int,
) -> EvalSummary:
    env = PlaywrightUIEnv(app_name=app_name, max_steps=steps)
    rewards: list[float] = []
    states: list[int] = []
    failures: list[int] = []
    seeded_counts: list[int] = []
    dead_steps = 0
    total_steps = 0
    union_bugs: set[str] = set()

    try:
        for _ in range(episodes):
            obs, mask = env.reset()
            ep_rew = 0.0
            last_info = None
            for _ in range(steps):
                act = agent_fn(env, obs, mask)
                obs, mask, rew, done, info = env.step(act)
                ep_rew += rew
                total_steps += 1
                if not info.dom_changed and not info.new_failures:
                    dead_steps += 1
                last_info = info
                if done:
                    break
            assert last_info is not None
            rewards.append(ep_rew)
            states.append(last_info.total_unique_states)
            failures.append(last_info.total_unique_failures)
            seeded_counts.append(len(last_info.seeded_bugs_hit))
            union_bugs.update(last_info.seeded_bugs_hit)
    finally:
        env.close()

    return EvalSummary(
        agent_name=agent_name,
        app_name=app_name,
        mean_reward=float(np.mean(rewards)),
        mean_states=float(np.mean(states)),
        mean_failures=float(np.mean(failures)),
        mean_seeded_bugs=float(np.mean(seeded_counts)),
        dead_step_rate=dead_steps / max(total_steps, 1),
        all_bugs_found=union_bugs,
    )


def print_table(summaries: list[EvalSummary]) -> None:
    print()
    print(f"{'App':<8} {'Agent':<22} {'Reward':>8} {'States':>7} {'FailSig':>8} {'SeedBugs':>9} {'Wasted%':>8}  Bugs Found (union)")
    print("-" * 112)
    for s in summaries:
        bugs_str = ", ".join(sorted(s.all_bugs_found)) or "(none)"
        print(
            f"{s.app_name:<8} {s.agent_name:<22} {s.mean_reward:8.2f} {s.mean_states:7.1f} "
            f"{s.mean_failures:8.1f} {s.mean_seeded_bugs:9.2f} {s.dead_step_rate * 100:7.1f}%  {bugs_str}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate rattle baselines and PPO checkpoint")
    parser.add_argument("--app", default="all", help="App name ('shop', 'tasks', or 'all')")
    parser.add_argument("--checkpoint", type=Path, default=None)
    parser.add_argument("--episodes", type=int, default=10)
    parser.add_argument("--steps", type=int, default=60)
    parser.add_argument("--seed", type=int, default=123)
    parser.add_argument("--baselines-only", action="store_true")
    args = parser.parse_args()

    apps = ["shop", "tasks"] if args.app == "all" else [args.app]
    policy: CandidateScorerPolicy | None = None
    if not args.baselines_only and args.checkpoint is not None:
        ckpt = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
        policy = CandidateScorerPolicy(feature_dim=ckpt.get("feature_dim", FEATURE_DIM))
        policy.load_state_dict(ckpt["state_dict"])
        policy.eval()

    summaries: list[EvalSummary] = []
    for app in apps:
        rng1 = np.random.default_rng(args.seed)
        rng2 = np.random.default_rng(args.seed)
        summaries.append(evaluate_agent("Random Monkey", _make_random_agent(rng1), app, args.episodes, args.steps))
        summaries.append(evaluate_agent("Least-Clicked", _make_least_clicked_agent(rng2), app, args.episodes, args.steps))
        if policy is not None:
            torch.manual_seed(args.seed)
            summaries.append(
                evaluate_agent("Rattle PPO (t=1.0)", _make_ppo_agent(policy, temperature=1.0), app, args.episodes, args.steps)
            )
            torch.manual_seed(args.seed)
            summaries.append(
                evaluate_agent("Rattle PPO (t=0.4)", _make_ppo_agent(policy, temperature=0.4), app, args.episodes, args.steps)
            )
            summaries.append(
                evaluate_agent("Rattle PPO (greedy)", _make_ppo_agent(policy, deterministic=True), app, args.episodes, args.steps)
            )

    print_table(summaries)


if __name__ == "__main__":
    main()
