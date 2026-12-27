"""Live iOS Simulator exploratory scanner using web-trained feeler PPO over XCUITest."""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch

from feeler.env import FEATURE_DIM
from feeler.ios_env import IOSSimulatorEnv
from feeler.policy import CandidateScorerPolicy, default_checkpoint_path
from feeler.scan import Finding, print_report


def _classify(sig: str) -> str:
    if sig.startswith("crash:"):
        return "crash"
    if sig.startswith("hang:"):
        return "hang"
    if sig.startswith("dead:"):
        return "dead"
    return "other"


def scan_ios(
    bundle_id: str,
    udid: str,
    checkpoint: Path | None = None,
    episodes: int = 1,
    steps: int = 45,
    temperature: float = 0.7,
    include_dead: bool = True,
    safe_mode: bool = True,
    relaunch: bool = False,
    reduce_motion: bool = True,
    verbose: bool = False,
    quiet: bool = False,
    dry_run: bool = False,
    port: int = 19876,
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

    env = IOSSimulatorEnv(
        bundle_id=bundle_id,
        udid=udid,
        port=port,
        max_steps=steps,
        safe_mode=safe_mode,
        relaunch_on_reset=relaunch,
        reduce_motion=reduce_motion,
    )
    t0 = time.time()
    findings: dict[str, Finding] = {}
    all_states: list[int] = []
    total_steps = 0

    try:
        if dry_run:
            env.reset()
            elems = env.current_elements()
            if not quiet:
                print(f"iOS XCUITest dry-run ({len(elems)} tappable elements, safe_mode={safe_mode}):")
                for e in elems:
                    print(f"  [{e['idx']:2d}] {e['role']:<10} ({e['axRole']:<13}) label={e['label']!r} sig={e['sig']!r}")
            return {
                "bundle_id": bundle_id,
                "udid": udid,
                "safe_mode": safe_mode,
                "elements_count": len(elems),
                "elements": [
                    {"idx": e["idx"], "role": e["role"], "axRole": e["axRole"], "label": e["label"], "sig": e["sig"]}
                    for e in elems
                ],
                "findings_count": 0,
                "findings": [],
            }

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
                    kind = _classify(sig)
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

    report = {
        "label": f"ios:{bundle_id}",
        "url": f"ios://{bundle_id}@{udid[:8]}",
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
    parser = argparse.ArgumentParser(description="Run feeler PPO on an iOS Simulator app via XCUITest")
    parser.add_argument("--bundle-id", required=True, help="Target iOS app bundle ID (e.g. com.dogukaank.glean)")
    parser.add_argument("--udid", required=True, help="Booted iOS Simulator UDID")
    parser.add_argument("--checkpoint", type=Path, default=None)
    parser.add_argument("--episodes", type=int, default=1)
    parser.add_argument("--steps", type=int, default=45)
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--port", type=int, default=19876)
    parser.add_argument("--unsafe", action="store_true", help="Disable safe-mode blocklist")
    parser.add_argument("--relaunch", action="store_true", help="Terminate and relaunch target app each episode")
    parser.add_argument("--no-reduce-motion", action="store_true", help="Keep default Simulator animations enabled")
    parser.add_argument("--dry-run", action="store_true", help="Print tappable XCUITest elements without tapping")
    parser.add_argument("--verbose", action="store_true", help="Print each step live")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    scan_ios(
        bundle_id=args.bundle_id,
        udid=args.udid,
        checkpoint=args.checkpoint,
        episodes=args.episodes,
        steps=args.steps,
        temperature=args.temperature,
        safe_mode=not args.unsafe,
        relaunch=args.relaunch,
        reduce_motion=not args.no_reduce_motion,
        verbose=args.verbose,
        dry_run=args.dry_run,
        port=args.port,
        seed=args.seed,
        out_path=args.out,
    )


if __name__ == "__main__":
    main()
