"""Live URL exploratory scanner with repro traces and old-vs-new version diffing."""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import torch

from feeler.env import FEATURE_DIM, PlaywrightUIEnv
from feeler.policy import CandidateScorerPolicy, default_checkpoint_path


@dataclass
class Finding:
    signature: str
    kind: str
    message: str
    url: str
    step_found: int
    episode_found: int
    repro_steps: list[str]


def _classify(sig: str) -> str:
    if sig.startswith("pageerror:"):
        return "pageerror"
    if sig.startswith("console:"):
        return "console"
    if sig.startswith("http"):
        return "http5xx"
    if sig.startswith("hang:"):
        return "hang"
    if sig.startswith("dead:"):
        return "dead"
    return "other"


def scan_url(
    url: str,
    checkpoint: Path | None = None,
    episodes: int = 5,
    steps: int = 60,
    temperature: float = 0.8,
    settle_ms: int = 45,
    include_dead: bool = False,
    seed: int = 42,
    label: str | None = None,
) -> dict:
    torch.manual_seed(seed)
    np.random.seed(seed)

    policy: CandidateScorerPolicy | None = None
    if checkpoint is not None:
        ckpt = torch.load(checkpoint, map_location="cpu", weights_only=True)
        policy = CandidateScorerPolicy(feature_dim=ckpt.get("feature_dim", FEATURE_DIM))
        policy.load_state_dict(ckpt["state_dict"])
        policy.eval()

    env = PlaywrightUIEnv(
        target_url=url,
        max_steps=steps,
        settle_ms=settle_ms,
    )
    t0 = time.time()
    findings: dict[str, Finding] = {}
    all_states: list[int] = []
    total_steps_run = 0
    rng = np.random.default_rng(seed)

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
                        torch.from_numpy(obs),
                        torch.from_numpy(mask),
                        deterministic=False,
                        temperature=temperature,
                    )
                else:
                    act = int(rng.choice(np.flatnonzero(mask)))

                obs, mask, _rew, done, info = env.step(act)
                total_steps_run += 1
                trace.append(info.action_detail)
                last_info = info

                for sig, raw in zip(info.new_failures, info.raw_failures):
                    kind = _classify(sig)
                    if kind == "dead" and not include_dead:
                        continue
                    prev = findings.get(sig)
                    # Keep the shortest repro trace seen for each unique failure signature.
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

    elapsed = time.time() - t0
    report = {
        "label": label or url,
        "url": url,
        "checkpoint": str(checkpoint) if checkpoint else "random",
        "episodes": episodes,
        "steps_per_episode": steps,
        "total_steps": total_steps_run,
        "elapsed_seconds": round(elapsed, 2),
        "mean_unique_states": round(float(np.mean(all_states)) if all_states else 0.0, 2),
        "findings_count": len(findings),
        "findings": [asdict(f) for f in sorted(findings.values(), key=lambda x: (x.kind, x.step_found, x.signature))],
    }
    return report


def print_report(report: dict) -> None:
    print()
    print(f"=== feeler scan: {report['label']} ===")
    print(
        f"URL: {report['url']} | steps={report['total_steps']} in {report['elapsed_seconds']}s | "
        f"mean_states={report['mean_unique_states']} | unique_findings={report['findings_count']}"
    )
    if not report["findings"]:
        print("  (no runtime errors found)")
        return
    for i, f in enumerate(report["findings"], 1):
        print(f"\n  [{i}] ({f['kind']}) {f['message']}")
        print(f"      url:   {f['url']}")
        print(f"      repro ({len(f['repro_steps'])} steps): " + " -> ".join(f["repro_steps"][-8:]))


def compare_reports(old_report: dict, new_report: dict) -> dict:
    old_map = {f["signature"]: f for f in old_report["findings"]}
    new_map = {f["signature"]: f for f in new_report["findings"]}

    fixed = [old_map[s] for s in sorted(old_map.keys() - new_map.keys())]
    persisting = [new_map[s] for s in sorted(old_map.keys() & new_map.keys())]
    regressions = [new_map[s] for s in sorted(new_map.keys() - old_map.keys())]

    return {
        "old_label": old_report["label"],
        "new_label": new_report["label"],
        "old_count": len(old_map),
        "new_count": len(new_map),
        "fixed": fixed,
        "persisting": persisting,
        "regressions": regressions,
    }


def print_diff(diff: dict) -> None:
    print()
    print(f"=== feeler diff: {diff['old_label']} -> {diff['new_label']} ===")
    print(
        f"Old findings: {diff['old_count']} | New findings: {diff['new_count']} | "
        f"Fixed: {len(diff['fixed'])} | Persisting: {len(diff['persisting'])} | Regressions: {len(diff['regressions'])}"
    )
    if diff["fixed"]:
        print("\nFIXED in new version:")
        for f in diff["fixed"]:
            print(f"  ✓ [{f['kind']}] {f['message']}")
            print(f"      old repro: {' -> '.join(f['repro_steps'][-8:])}")
    if diff["regressions"]:
        print("\nREGRESSIONS introduced in new version:")
        for f in diff["regressions"]:
            print(f"  ✗ [{f['kind']}] {f['message']}")
            print(f"      repro: {' -> '.join(f['repro_steps'][-8:])}")
    if diff["persisting"]:
        print("\nSTILL PRESENT:")
        for f in diff["persisting"]:
            print(f"  • [{f['kind']}] {f['message']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Scan a live URL with feeler PPO or diff two scan reports")
    parser.add_argument("--url", type=str, default=None, help="Target URL to scan (e.g. http://localhost:5173)")
    parser.add_argument("--checkpoint", type=Path, default=None, help="Path to PPO checkpoint (defaults to bundled 205 KB weights)")
    parser.add_argument("--random", action="store_true", help="Use random baseline instead of checkpoint")
    parser.add_argument("--episodes", type=int, default=5)
    parser.add_argument("--steps", type=int, default=60)
    parser.add_argument("--temperature", type=float, default=0.8)
    parser.add_argument("--settle-ms", type=int, default=45)
    parser.add_argument("--include-dead", action="store_true", help="Include dead-button findings in report")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--label", type=str, default=None)
    parser.add_argument("--out", type=Path, default=None, help="Write JSON report to this path")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("OLD_JSON", "NEW_JSON"), default=None)
    args = parser.parse_args()

    if args.compare:
        old_rep = json.loads(args.compare[0].read_text(encoding="utf-8"))
        new_rep = json.loads(args.compare[1].read_text(encoding="utf-8"))
        print_diff(compare_reports(old_rep, new_rep))
        return

    if not args.url:
        parser.error("Provide --url to scan, or --compare OLD.json NEW.json")

    ckpt = None if args.random else (args.checkpoint or default_checkpoint_path())
    report = scan_url(
        url=args.url,
        checkpoint=ckpt,
        episodes=args.episodes,
        steps=args.steps,
        temperature=args.temperature,
        settle_ms=args.settle_ms,
        include_dead=args.include_dead,
        seed=args.seed,
        label=args.label,
    )
    print_report(report)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\n[feeler] saved report -> {args.out}")


if __name__ == "__main__":
    main()
