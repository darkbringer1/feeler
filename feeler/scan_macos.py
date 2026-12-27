"""Native macOS zero-shot scanner & benchmark using web-trained feeler PPO over AXUIElement."""

from __future__ import annotations

import argparse
import json
import shlex
import sys
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch

from feeler.env import FEATURE_DIM
from feeler.macos_env import MacOSAXEnv, ensure_native_binaries
from feeler.policy import CandidateScorerPolicy, default_checkpoint_path
from feeler.scan import Finding, print_report


def _classify_native(sig: str) -> str:
    if sig.startswith("crash:"):
        return "crash"
    if sig.startswith("stderr:"):
        return "runtime_error"
    if sig.startswith("hang:"):
        return "hang"
    if sig.startswith("dead:"):
        return "dead"
    return "other"


def benchmark_macos_demo(
    checkpoint: Path | None,
    episodes: int = 5,
    steps: int = 45,
    seed: int = 42,
    crash_on_wipe: bool = False,
) -> None:
    ax_bin, demo_bin = ensure_native_binaries()
    app_cmd = [str(demo_bin)] + (["--crash-on-wipe"] if crash_on_wipe else [])

    policy: CandidateScorerPolicy | None = None
    if checkpoint is not None and checkpoint.exists():
        ckpt = torch.load(checkpoint, map_location="cpu", weights_only=True)
        policy = CandidateScorerPolicy(feature_dim=ckpt.get("feature_dim", FEATURE_DIM))
        policy.load_state_dict(ckpt["state_dict"])
        policy.eval()

    agents: list[tuple[str, object]] = [
        ("Random Monkey", lambda env, obs, mask, rng: int(rng.choice(np.flatnonzero(mask)))),
        (
            "Least-Clicked",
            lambda env, obs, mask, rng: int(
                rng.choice(np.flatnonzero(np.array(env.element_click_counts()) == min(env.element_click_counts())))
            ),
        ),
    ]
    if policy is not None:
        agents.append(
            (
                "Web PPO (t=1.0, 0-shot)",
                lambda env, obs, mask, rng: policy.act(
                    torch.from_numpy(obs), torch.from_numpy(mask), deterministic=False, temperature=1.0
                )[0],
            )
        )
        agents.append(
            (
                "Web PPO (t=0.5, 0-shot)",
                lambda env, obs, mask, rng: policy.act(
                    torch.from_numpy(obs), torch.from_numpy(mask), deterministic=False, temperature=0.5
                )[0],
            )
        )

    print()
    print(f"=== Native macOS SwiftUI Zero-Shot Transfer Benchmark (LedgerMac, 5 seeded bugs, {episodes} eps x {steps} steps) ===")
    print(f"{'Agent':<24} {'Reward':>7} {'States':>7} {'Bugs/ep':>8} {'Union':>6} {'Waste%':>7}  Bugs Found")
    print("-" * 112)

    for name, fn in agents:
        torch.manual_seed(seed)
        rng = np.random.default_rng(seed)
        env = MacOSAXEnv(app_cmd=app_cmd, max_steps=steps, settle_ms=80, ax_binary=ax_bin)
        rews, states, bugs_ep = [], [], []
        wasted, total_steps = 0, 0
        union_bugs: set[str] = set()
        try:
            for _ in range(episodes):
                obs, mask = env.reset()
                ep_r = 0.0
                last_info = None
                for _ in range(steps):
                    if not bool(mask.any()):
                        break
                    act = fn(env, obs, mask, rng)
                    obs, mask, r, done, info = env.step(act)
                    ep_r += r
                    total_steps += 1
                    if not info.dom_changed and not info.new_failures:
                        wasted += 1
                    last_info = info
                    if done:
                        break
                if last_info is not None:
                    rews.append(ep_r)
                    states.append(last_info.total_unique_states)
                    bugs_ep.append(len(last_info.seeded_bugs_hit))
                    union_bugs.update(last_info.seeded_bugs_hit)
        finally:
            env.close()

        bugs_str = ", ".join(sorted(union_bugs)) or "(none)"
        print(
            f"{name:<24} {np.mean(rews):7.2f} {np.mean(states):7.1f} {np.mean(bugs_ep):8.2f} "
            f"{f'{len(union_bugs)}/5':>6} {(wasted / max(total_steps, 1)) * 100:6.1f}%  {bugs_str}"
        )


def scan_macos(
    app_cmd: list[str] | None = None,
    pid: int | None = None,
    checkpoint: Path | None = None,
    episodes: int = 3,
    steps: int = 45,
    temperature: float = 0.8,
    include_dead: bool = True,
    safe_mode: bool = False,
    verbose: bool = False,
    quiet: bool = False,
    seed: int = 42,
    out_path: Path | None = None,
) -> dict:
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    resolved_ckpt = checkpoint if checkpoint is not None else default_checkpoint_path()
    policy: CandidateScorerPolicy | None = None
    if resolved_ckpt is not None and resolved_ckpt.exists():
        ckpt = torch.load(resolved_ckpt, map_location="cpu", weights_only=True)
        policy = CandidateScorerPolicy(feature_dim=ckpt.get("feature_dim", FEATURE_DIM))
        policy.load_state_dict(ckpt["state_dict"])
        policy.eval()

    env = MacOSAXEnv(app_cmd=app_cmd, pid=pid, max_steps=steps, settle_ms=110, safe_mode=safe_mode)
    t0 = time.time()
    findings: dict[str, Finding] = {}
    all_states: list[int] = []
    total_steps = 0

    try:
        for ep in range(1, episodes + 1):
            obs, mask = env.reset()
            trace: list[str] = []
            last_info = None
            for step_i in range(1, steps + 1):
                if not bool(mask.any()):
                    break
                if policy is not None:
                    act, _, _ = policy.act(
                        torch.from_numpy(obs), torch.from_numpy(mask), deterministic=False, temperature=temperature
                    )
                else:
                    act = int(rng.choice(np.flatnonzero(mask)))
                obs, mask, _r, done, info = env.step(act)
                total_steps += 1
                trace.append(info.action_detail)
                last_info = info
                if verbose:
                    tag = "NEW" if info.new_state else ("CHG" if info.dom_changed else "NOP")
                    fail_txt = f" FAIL={info.new_failures}" if info.new_failures else ""
                    stream = sys.stderr if quiet else sys.stdout
                    print(
                        f"  [ep {ep} s{step_i:02d}] {tag} | {info.action_detail} (elems={info.num_elements}){fail_txt}",
                        file=stream,
                    )
                for sig, raw in zip(info.new_failures, info.raw_failures):
                    kind = _classify_native(sig)
                    if kind == "dead" and not include_dead:
                        continue
                    prev = findings.get(sig)
                    if prev is None or len(trace) < len(prev.repro_steps):
                        findings[sig] = Finding(
                            signature=sig,
                            kind=kind,
                            message=raw,
                            url=info.page_url,
                            step_found=step_i,
                            episode_found=ep,
                            repro_steps=list(trace),
                        )
                if done:
                    break
            if last_info is not None:
                all_states.append(last_info.total_unique_states)
    finally:
        env.close()

    label = " ".join(app_cmd) if app_cmd else f"pid:{pid}"
    report = {
        "label": label,
        "url": f"macos://{label}",
        "checkpoint": str(resolved_ckpt) if resolved_ckpt else "random",
        "episodes": episodes,
        "steps_per_episode": steps,
        "total_steps": total_steps,
        "elapsed_seconds": round(time.time() - t0, 2),
        "mean_unique_states": round(float(np.mean(all_states)) if all_states else 0.0, 2),
        "findings_count": len(findings),
        "findings": [asdict(f) for f in sorted(findings.values(), key=lambda x: (x.kind, x.step_found, x.signature))],
    }
    if not quiet:
        print_report(report)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run feeler on native macOS apps via AXUIElement")
    parser.add_argument("--benchmark", action="store_true", help="Benchmark Random vs Least-Clicked vs Web PPO on LedgerMac")
    parser.add_argument("--app-cmd", type=str, default=None, help="Command to launch target macOS app")
    parser.add_argument("--pid", type=int, default=None, help="Attach to running macOS app PID")
    parser.add_argument("--safe", action="store_true", help="Block destructive/auth/billing/external controls")
    parser.add_argument("--dry-run", action="store_true", help="Only print AX snapshot without clicking")
    parser.add_argument("--verbose", action="store_true", help="Print every action and state transition live")
    parser.add_argument("--checkpoint", type=Path, default=None)
    parser.add_argument("--episodes", type=int, default=5)
    parser.add_argument("--steps", type=int, default=45)
    parser.add_argument("--temperature", type=float, default=0.8)
    parser.add_argument("--crash-on-wipe", action="store_true", help="Enable real fatalError SIGTRAP crash in LedgerMac")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    if args.benchmark:
        benchmark_macos_demo(
            checkpoint=args.checkpoint or default_checkpoint_path(),
            episodes=args.episodes,
            steps=args.steps,
            seed=args.seed,
            crash_on_wipe=args.crash_on_wipe,
        )
        return

    cmd = shlex.split(args.app_cmd) if args.app_cmd else None
    if cmd is None and args.pid is None:
        _, demo_bin = ensure_native_binaries()
        cmd = [str(demo_bin)] + (["--crash-on-wipe"] if args.crash_on_wipe else [])

    # Default safe_mode ON whenever attaching to a live --pid unless explicitly scanning a sandbox binary.
    safe_mode = args.safe or (args.pid is not None)

    if args.dry_run:
        env = MacOSAXEnv(app_cmd=cmd, pid=args.pid, max_steps=1, safe_mode=safe_mode)
        try:
            env.reset()
            elems = env.current_elements()
            print(f"AX dry-run ({len(elems)} clickable elements, safe_mode={safe_mode}):")
            for e in elems:
                print(f"  [{e['idx']:2d}] {e['role']:<10} ({e['axRole']:<14}) label={e['label']!r} sig={e['sig']!r}")
        finally:
            env.close()
        return

    scan_macos(
        app_cmd=cmd,
        pid=args.pid,
        checkpoint=args.checkpoint,
        episodes=args.episodes,
        steps=args.steps,
        temperature=args.temperature,
        safe_mode=safe_mode,
        verbose=args.verbose,
        seed=args.seed,
        out_path=args.out,
    )


if __name__ == "__main__":
    main()
