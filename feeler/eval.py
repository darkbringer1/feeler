"""Head-to-head benchmark across held-out apps: Random Monkey vs Least-Clicked vs Feeler PPO."""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import torch

from feeler.env import FEATURE_DIM, PlaywrightUIEnv
from feeler.policy import CandidateScorerPolicy

ALL_BENCHMARK_APPS = ("shop", "tasks", "crm", "banking", "async_app")
EXPECTED_BUG_COUNTS = {"shop": 8, "tasks": 6, "crm": 7, "banking": 7, "async_app": 6}


@dataclass
class EvalSummary:
    agent_name: str
    app_name: str
    mean_reward: float
    mean_states: float
    mean_failures: float
    mean_seeded_bugs: float
    dead_step_rate: float
    mean_steps_to_3_bugs: float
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
    steps_to_3: list[int] = []
    dead_steps = 0
    total_steps = 0
    union_bugs: set[str] = set()

    try:
        for _ in range(episodes):
            obs, mask = env.reset()
            ep_rew = 0.0
            last_info = None
            hit_3_at = steps
            for step_i in range(1, steps + 1):
                act = agent_fn(env, obs, mask)
                obs, mask, rew, done, info = env.step(act)
                ep_rew += rew
                total_steps += 1
                if not info.dom_changed and not info.new_failures:
                    dead_steps += 1
                if hit_3_at == steps and len(info.seeded_bugs_hit) >= 3:
                    hit_3_at = step_i
                last_info = info
                if done:
                    break
            assert last_info is not None
            rewards.append(ep_rew)
            states.append(last_info.total_unique_states)
            failures.append(last_info.total_unique_failures)
            seeded_counts.append(len(last_info.seeded_bugs_hit))
            steps_to_3.append(hit_3_at)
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
        mean_steps_to_3_bugs=float(np.mean(steps_to_3)),
        all_bugs_found=union_bugs,
    )


def print_table(summaries: list[EvalSummary]) -> None:
    print()
    print(
        f"{'App':<8} {'Agent':<20} {'Reward':>7} {'States':>7} {'Bugs/ep':>8} "
        f"{'Union':>6} {'Stp->3':>7} {'Waste%':>7}  Bugs Found"
    )
    print("-" * 124)
    for s in summaries:
        total = EXPECTED_BUG_COUNTS.get(s.app_name, 0)
        union_str = f"{len(s.all_bugs_found)}/{total}" if total else str(len(s.all_bugs_found))
        bugs_str = ", ".join(sorted(s.all_bugs_found)) or "(none)"
        print(
            f"{s.app_name:<8} {s.agent_name:<20} {s.mean_reward:7.2f} {s.mean_states:7.1f} "
            f"{s.mean_seeded_bugs:8.2f} {union_str:>6} {s.mean_steps_to_3_bugs:7.1f} "
            f"{s.dead_step_rate * 100:6.1f}%  {bugs_str}"
        )

    # Aggregate summary across apps if more than 1 app evaluated.
    apps_seen = {s.app_name for s in summaries}
    if len(apps_seen) > 1:
        by_agent: dict[str, list[EvalSummary]] = defaultdict(list)
        for s in summaries:
            by_agent[s.agent_name].append(s)
        total_possible = sum(EXPECTED_BUG_COUNTS.get(a, 0) for a in apps_seen)
        print()
        print(f"=== Aggregate Zero-Shot Summary ({len(apps_seen)} held-out apps, {total_possible} total seeded bugs) ===")
        print(f"{'Agent':<20} {'MeanRew':>8} {'MeanSt':>7} {'Bugs/ep':>8} {'TotalUnion':>11} {'Stp->3':>7} {'Waste%':>7}")
        print("-" * 76)
        for agent_name, rows in by_agent.items():
            total_union = sum(len(r.all_bugs_found) for r in rows)
            print(
                f"{agent_name:<20} "
                f"{np.mean([r.mean_reward for r in rows]):8.2f} "
                f"{np.mean([r.mean_states for r in rows]):7.1f} "
                f"{np.mean([r.mean_seeded_bugs for r in rows]):8.2f} "
                f"{f'{total_union}/{total_possible}':>11} "
                f"{np.mean([r.mean_steps_to_3_bugs for r in rows]):7.1f} "
                f"{np.mean([r.dead_step_rate for r in rows]) * 100:6.1f}%"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate feeler baselines and PPO checkpoint")
    parser.add_argument(
        "--app",
        default="all",
        help="App name ('shop', 'tasks', 'crm', 'banking', comma-separated, or 'all')",
    )
    parser.add_argument("--checkpoint", type=Path, default=None)
    parser.add_argument("--episodes", type=int, default=10)
    parser.add_argument("--steps", type=int, default=60)
    parser.add_argument("--seed", type=int, default=123)
    parser.add_argument("--baselines-only", action="store_true")
    args = parser.parse_args()

    if args.app == "all":
        apps = list(ALL_BENCHMARK_APPS)
    else:
        apps = [a.strip() for a in args.app.split(",") if a.strip()]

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
                evaluate_agent("Feeler PPO (t=1.0)", _make_ppo_agent(policy, temperature=1.0), app, args.episodes, args.steps)
            )
            torch.manual_seed(args.seed)
            summaries.append(
                evaluate_agent("Feeler PPO (t=0.5)", _make_ppo_agent(policy, temperature=0.5), app, args.episodes, args.steps)
            )
            summaries.append(
                evaluate_agent("Feeler PPO (greedy)", _make_ppo_agent(policy, deterministic=True), app, args.episodes, args.steps)
            )

    print_table(summaries)


if __name__ == "__main__":
    main()
