"""Unified, agent-friendly CLI for feeler (Web, macOS, iOS Simulator, diffing, doctor)."""

from __future__ import annotations

import argparse
import json
import platform
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from feeler.policy import default_checkpoint_path

__version__ = "0.1.0"


def _emit_error(message: str, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"error": message}, indent=2))
    else:
        print(f"error: {message}", file=sys.stderr)
    return 2


def _resolve_pid_by_name(app_name: str) -> int | None:
    for flags in (["-x", app_name], ["-i", app_name]):
        res = subprocess.run(["pgrep", *flags], capture_output=True, text=True)
        if res.returncode == 0:
            lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip().isdigit()]
            if lines:
                return int(lines[0])
    return None


def _list_booted_simulators() -> list[dict[str, str]]:
    if shutil.which("xcrun") is None:
        return []
    res = subprocess.run(
        ["xcrun", "simctl", "list", "devices", "booted", "-j"],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return []
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError:
        return []
    out: list[dict[str, str]] = []
    for runtime, devices in (data.get("devices") or {}).items():
        for d in devices:
            if d.get("state") == "Booted":
                out.append(
                    {
                        "name": str(d.get("name", "")),
                        "udid": str(d.get("udid", "")),
                        "runtime": str(runtime).rsplit(".", 1)[-1],
                    }
                )
    return out


def _cmd_setup(args: argparse.Namespace) -> int:
    res = subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=False)
    return int(res.returncode)


def _cmd_doctor(args: argparse.Namespace) -> int:
    ckpt = default_checkpoint_path()
    playwright_ok = False
    chromium_path: str | None = None
    try:
        import playwright  # noqa: F401

        playwright_ok = True
        for cache_root in (
            Path.home() / "Library" / "Caches" / "ms-playwright",
            Path.home() / ".cache" / "ms-playwright",
        ):
            if cache_root.exists():
                hits = sorted(
                    list(cache_root.glob("chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"))
                    + list(cache_root.glob("chromium-*/chrome-*/chrome")),
                    reverse=True,
                )
                if hits:
                    chromium_path = str(hits[0])
                    break
    except Exception:
        playwright_ok = False

    is_macos = platform.system() == "Darwin"
    swiftc_path = shutil.which("swiftc")
    xcodegen_path = shutil.which("xcodegen")
    simulators = _list_booted_simulators() if is_macos else []

    info: dict[str, Any] = {
        "version": __version__,
        "platform": platform.system(),
        "python": platform.python_version(),
        "checkpoint": {
            "found": ckpt is not None and ckpt.exists(),
            "path": str(ckpt) if ckpt else None,
            "size_kb": round(ckpt.stat().st_size / 1024, 1) if (ckpt and ckpt.exists()) else None,
        },
        "web": {
            "ready": playwright_ok,
            "chromium_fallback": chromium_path,
        },
        "macos": {
            "supported": is_macos,
            "swiftc": swiftc_path is not None,
        },
        "ios": {
            "supported": is_macos,
            "xcodegen": xcodegen_path is not None,
            "booted_simulators": simulators,
        },
    }

    if args.json:
        print(json.dumps(info, indent=2))
        return 0

    print(f"feeler {info['version']} ({info['platform']}, Python {info['python']})")
    ck = info["checkpoint"]
    print(f"  weights:  {'OK' if ck['found'] else 'MISSING'} ({ck['path']} · {ck['size_kb']} KB)")
    print(f"  web:      {'OK' if info['web']['ready'] else 'MISSING Playwright'}")
    print(f"  macos:    {'OK (swiftc ready)' if (is_macos and swiftc_path) else 'unavailable'}")
    if is_macos:
        sim_txt = ", ".join(f"{s['name']} ({s['udid']})" for s in simulators) or "none booted"
        print(f"  ios:      xcodegen={'OK' if xcodegen_path else 'missing'} | booted={sim_txt}")
    return 0


def _cmd_web(args: argparse.Namespace) -> int:
    from feeler.scan import print_report, scan_url

    ckpt = None if args.random else (args.checkpoint or default_checkpoint_path())
    if not args.random and (ckpt is None or not ckpt.exists()):
        return _emit_error(f"checkpoint not found: {ckpt}", args.json)

    try:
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
    except Exception as exc:
        return _emit_error(str(exc), args.json)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)
        if args.out is not None:
            print(f"\n[feeler] saved report -> {args.out}")

    if args.fail_on_findings and report["findings_count"] > 0:
        return 1
    return 0


def _cmd_macos(args: argparse.Namespace) -> int:
    if platform.system() != "Darwin":
        return _emit_error("feeler macos requires macOS", args.json)

    from feeler.macos_env import MacOSAXEnv, ensure_native_binaries
    from feeler.scan_macos import benchmark_macos_demo, scan_macos

    ckpt = None if args.random else (args.checkpoint or default_checkpoint_path())

    if args.benchmark:
        benchmark_macos_demo(
            checkpoint=ckpt,
            episodes=args.episodes,
            steps=args.steps,
            seed=args.seed,
            crash_on_wipe=args.crash_on_wipe,
        )
        return 0

    pid = args.pid
    if pid is None and args.app_name:
        pid = _resolve_pid_by_name(args.app_name)
        if pid is None:
            return _emit_error(f"no running macOS process matched --app-name {args.app_name!r}", args.json)

    cmd = shlex.split(args.app_cmd) if args.app_cmd else None
    if cmd is None and pid is None:
        _, demo_bin = ensure_native_binaries()
        cmd = [str(demo_bin)] + (["--crash-on-wipe"] if args.crash_on_wipe else [])

    # Default safe mode ON for live running apps unless explicitly overridden with --unsafe.
    safe_mode = False if args.unsafe else (args.safe or pid is not None)

    if args.dry_run:
        env = MacOSAXEnv(app_cmd=cmd, pid=pid, max_steps=1, safe_mode=safe_mode)
        try:
            env.reset()
            elems = env.current_elements()
        except Exception as exc:
            return _emit_error(str(exc), args.json)
        finally:
            env.close()
        payload = {
            "target": args.app_name or (f"pid:{pid}" if pid else " ".join(cmd or [])),
            "pid": pid,
            "safe_mode": safe_mode,
            "elements_count": len(elems),
            "elements": [
                {"idx": e["idx"], "role": e["role"], "axRole": e["axRole"], "label": e["label"], "sig": e["sig"]}
                for e in elems
            ],
            "findings_count": 0,
            "findings": [],
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"AX dry-run ({len(elems)} clickable elements, safe_mode={safe_mode}):")
            for e in elems:
                print(f"  [{e['idx']:2d}] {e['role']:<10} ({e['axRole']:<14}) label={e['label']!r} sig={e['sig']!r}")
        return 0

    try:
        report = scan_macos(
            app_cmd=cmd,
            pid=pid,
            checkpoint=ckpt,
            episodes=args.episodes,
            steps=args.steps,
            temperature=args.temperature,
            include_dead=not args.no_dead,
            safe_mode=safe_mode,
            verbose=args.verbose,
            quiet=args.json,
            seed=args.seed,
            out_path=args.out,
        )
    except Exception as exc:
        return _emit_error(str(exc), args.json)

    if args.json:
        print(json.dumps(report, indent=2))
    elif args.out is not None:
        print(f"\n[feeler] saved report -> {args.out}")

    if args.fail_on_findings and report["findings_count"] > 0:
        return 1
    return 0


def _cmd_ios(args: argparse.Namespace) -> int:
    if platform.system() != "Darwin":
        return _emit_error("feeler ios requires macOS with Xcode & iOS Simulator", args.json)

    from feeler.scan_ios import scan_ios

    udid = args.udid
    if not udid:
        booted = _list_booted_simulators()
        if not booted:
            return _emit_error(
                "no booted iOS Simulator found (boot one in Simulator.app or pass --udid)",
                args.json,
            )
        udid = booted[0]["udid"]
        if len(booted) > 1:
            print(
                f"[feeler] multiple booted simulators detected; using {booted[0]['name']} ({udid}). Pass --udid to pick another.",
                file=sys.stderr,
            )

    ckpt = None if args.random else (args.checkpoint or default_checkpoint_path())
    try:
        report = scan_ios(
            bundle_id=args.bundle_id,
            udid=udid,
            checkpoint=ckpt,
            episodes=args.episodes,
            steps=args.steps,
            temperature=args.temperature,
            include_dead=not args.no_dead,
            safe_mode=not args.unsafe,
            relaunch=args.relaunch,
            reduce_motion=not args.no_reduce_motion,
            verbose=args.verbose,
            quiet=args.json,
            dry_run=args.dry_run,
            port=args.port,
            seed=args.seed,
            out_path=args.out,
        )
    except Exception as exc:
        return _emit_error(str(exc), args.json)

    if args.json:
        print(json.dumps(report, indent=2))
    elif args.out is not None and not args.dry_run:
        print(f"\n[feeler] saved report -> {args.out}")

    if args.fail_on_findings and report.get("findings_count", 0) > 0:
        return 1
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    from feeler.scan import compare_reports, print_diff

    try:
        old_rep = json.loads(args.old_json.read_text(encoding="utf-8"))
        new_rep = json.loads(args.new_json.read_text(encoding="utf-8"))
    except Exception as exc:
        return _emit_error(f"failed to load report JSON: {exc}", args.json)

    diff = compare_reports(old_rep, new_rep)
    if args.json:
        print(json.dumps(diff, indent=2))
    else:
        print_diff(diff)

    if args.fail_on_regressions and len(diff["regressions"]) > 0:
        return 1
    return 0


def _cmd_passthrough(module_name: str, extra_args: list[str]) -> int:
    import importlib

    mod = importlib.import_module(module_name)
    prev_argv = sys.argv
    try:
        sys.argv = [f"feeler {module_name.split('.')[-1]}", *extra_args]
        mod.main()
        return 0
    finally:
        sys.argv = prev_argv


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="feeler",
        description="A 205 KB zero-vision RL agent that explores Web, macOS, and iOS UIs to find real bugs.",
        epilog=(
            "Examples for humans & AI agents:\n"
            "  feeler doctor --json\n"
            "  feeler web http://127.0.0.1:3000 --episodes 3 --steps 60 --json --fail-on-findings\n"
            "  feeler macos --app-name MyApp --dry-run --json\n"
            "  feeler ios com.example.app --steps 40 --json\n"
            "  feeler compare before.json after.json --json --fail-on-regressions\n"
            "\n"
            "Exit codes: 0 = ok, 1 = findings/regressions found (with --fail-on-*), 2 = config/runtime error."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"feeler {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    # doctor
    p_doc = sub.add_parser("doctor", help="Check bundled weights, Playwright, macOS AX, and booted iOS simulators")
    p_doc.add_argument("--json", action="store_true", help="Emit pure JSON to stdout")
    p_doc.set_defaults(handler=_cmd_doctor)

    # setup
    p_setup = sub.add_parser("setup", help="Install Playwright headless Chromium for web scanning")
    p_setup.set_defaults(handler=_cmd_setup)

    # web (alias: scan)
    p_web = sub.add_parser("web", aliases=["scan"], help="Explore a live web URL with headless Chromium")
    p_web.add_argument("url", help="Target URL (e.g. http://127.0.0.1:5173)")
    p_web.add_argument("--episodes", type=int, default=3, help="Number of exploratory episodes (default: 3)")
    p_web.add_argument("--steps", type=int, default=60, help="Max actions per episode (default: 60)")
    p_web.add_argument("--temperature", type=float, default=0.7, help="Policy sampling temperature (default: 0.7)")
    p_web.add_argument("--settle-ms", type=int, default=45, help="Post-action settle wait in ms (default: 45)")
    p_web.add_argument("--include-dead", action="store_true", help="Include dead-button findings in report")
    p_web.add_argument("--checkpoint", type=Path, default=None, help="Custom .pt checkpoint (defaults to bundled weights)")
    p_web.add_argument("--random", action="store_true", help="Use random monkey baseline instead of PPO")
    p_web.add_argument("--seed", type=int, default=42)
    p_web.add_argument("--label", type=str, default=None)
    p_web.add_argument("--out", type=Path, default=None, help="Save full JSON report to path")
    p_web.add_argument("--json", action="store_true", help="Emit pure JSON report to stdout")
    p_web.add_argument("--fail-on-findings", action="store_true", help="Exit 1 if any finding is discovered")
    p_web.set_defaults(handler=_cmd_web)

    # macos
    p_mac = sub.add_parser("macos", help="Explore a native macOS or Mac Catalyst app via AXUIElement")
    p_mac.add_argument("--app-name", type=str, default=None, help="Running macOS process name (resolved via pgrep)")
    p_mac.add_argument("--pid", type=int, default=None, help="Running macOS process PID")
    p_mac.add_argument("--app-cmd", type=str, default=None, help="Command to launch a target macOS app binary")
    p_mac.add_argument("--episodes", type=int, default=1, help="Number of episodes (default: 1)")
    p_mac.add_argument("--steps", type=int, default=45, help="Max actions per episode (default: 45)")
    p_mac.add_argument("--temperature", type=float, default=0.7)
    p_mac.add_argument("--safe", action="store_true", help="Block destructive/auth/billing/external controls (default on for --pid/--app-name)")
    p_mac.add_argument("--unsafe", action="store_true", help="Disable safe-mode blocklist")
    p_mac.add_argument("--no-dead", action="store_true", help="Exclude dead-control findings (only report crashes/errors/hangs)")
    p_mac.add_argument("--dry-run", action="store_true", help="Inspect AX tree without clicking anything")
    p_mac.add_argument("--verbose", action="store_true", help="Log every action live (sent to stderr when --json is set)")
    p_mac.add_argument("--benchmark", action="store_true", help="Run Web->macOS transfer benchmark on bundled LedgerMac")
    p_mac.add_argument("--crash-on-wipe", action="store_true", help="Enable Swift fatalError SIGTRAP in LedgerMac demo")
    p_mac.add_argument("--checkpoint", type=Path, default=None)
    p_mac.add_argument("--random", action="store_true")
    p_mac.add_argument("--seed", type=int, default=42)
    p_mac.add_argument("--out", type=Path, default=None)
    p_mac.add_argument("--json", action="store_true", help="Emit pure JSON to stdout")
    p_mac.add_argument("--fail-on-findings", action="store_true", help="Exit 1 if any finding is discovered")
    p_mac.set_defaults(handler=_cmd_macos)

    # ios
    p_ios = sub.add_parser("ios", help="Explore an iOS Simulator app via official Apple XCUITest bridge")
    p_ios.add_argument("bundle_id", help="Target iOS app bundle ID (e.g. com.example.app)")
    p_ios.add_argument("--udid", type=str, default=None, help="Booted iOS Simulator UDID (auto-detected if omitted)")
    p_ios.add_argument("--episodes", type=int, default=1, help="Number of episodes (default: 1)")
    p_ios.add_argument("--steps", type=int, default=45, help="Max actions per episode (default: 45)")
    p_ios.add_argument("--temperature", type=float, default=0.7)
    p_ios.add_argument("--port", type=int, default=19876)
    p_ios.add_argument("--unsafe", action="store_true", help="Disable safe-mode blocklist")
    p_ios.add_argument("--no-dead", action="store_true", help="Exclude dead-control findings")
    p_ios.add_argument("--relaunch", action="store_true", help="Terminate and relaunch target app each episode")
    p_ios.add_argument("--no-reduce-motion", action="store_true", help="Keep default Simulator animations enabled")
    p_ios.add_argument("--dry-run", action="store_true", help="Inspect XCUITest tree without tapping anything")
    p_ios.add_argument("--verbose", action="store_true", help="Log every tap live (sent to stderr when --json is set)")
    p_ios.add_argument("--checkpoint", type=Path, default=None)
    p_ios.add_argument("--random", action="store_true")
    p_ios.add_argument("--seed", type=int, default=42)
    p_ios.add_argument("--out", type=Path, default=None)
    p_ios.add_argument("--json", action="store_true", help="Emit pure JSON to stdout")
    p_ios.add_argument("--fail-on-findings", action="store_true", help="Exit 1 if any finding is discovered")
    p_ios.set_defaults(handler=_cmd_ios)

    # compare
    p_cmp = sub.add_parser("compare", help="Diff two JSON scan reports into fixed, persisting, and regressions")
    p_cmp.add_argument("old_json", type=Path, help="Baseline report JSON")
    p_cmp.add_argument("new_json", type=Path, help="Candidate report JSON")
    p_cmp.add_argument("--json", action="store_true", help="Emit pure JSON diff to stdout")
    p_cmp.add_argument("--fail-on-regressions", action="store_true", help="Exit 1 if new regressions were introduced")
    p_cmp.set_defaults(handler=_cmd_compare)

    # eval & train passthrough
    p_eval = sub.add_parser("eval", help="Run the 5-app held-out benchmark suite (passes flags to feeler.eval)")
    p_eval.add_argument("args", nargs=argparse.REMAINDER)
    p_eval.set_defaults(handler=lambda a: _cmd_passthrough("feeler.eval", a.args))

    p_train = sub.add_parser("train", help="Train a PPO policy checkpoint (passes flags to feeler.train)")
    p_train.add_argument("args", nargs=argparse.REMAINDER)
    p_train.set_defaults(handler=lambda a: _cmd_passthrough("feeler.train", a.args))

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    code = args.handler(args)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
