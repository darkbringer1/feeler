---
name: feeler
description: >-
  Run autonomous exploratory UI bug-hunting on Web apps (Playwright), native
  macOS apps (AXUIElement), and iOS Simulator apps (XCUITest) using feeler's
  bundled 205 KB RL policy. Use after implementing UI changes, before opening a
  PR, to verify fixes against a baseline report, or whenever you want fast
  zero-script smoke/regression testing with exact repro steps.
---

# feeler — Autonomous UI Bug-Hunter for Coding Agents

`feeler` explores a running UI through its Accessibility / DOM tree (no screenshots, no vision LLM calls, <1 ms policy inference) and returns structured JSON findings with exact step-by-step reproduction traces.

## 1. Preflight check

Always start by checking which targets are ready on this machine:

```bash
feeler doctor --json
```

Verify `checkpoint.found == true` (the 205 KB `feeler_v2.pt` weights ship bundled inside the package).

## 2. Standard agent verification loop

### Web app (dev server or staging URL)

```bash
# Baseline scan before your edit (optional, for regression diffing)
feeler web http://127.0.0.1:3000 --episodes 3 --steps 60 --out /tmp/feeler-before.json --json

# After your edit: scan and fail with exit code 1 if any runtime error, 5xx, or hang is found
feeler web http://127.0.0.1:3000 --episodes 3 --steps 60 --out /tmp/feeler-after.json --json --fail-on-findings

# Compare before vs after (exit 1 only on newly introduced regressions)
feeler compare /tmp/feeler-before.json /tmp/feeler-after.json --json --fail-on-regressions
```

Pass `--include-dead` when you also want to catch enabled buttons/links that produce zero DOM or network effect.

### Native macOS app (AXUIElement)

```bash
# 1. Inspect the accessibility tree safely without clicking anything
feeler macos --app-name MyApp --dry-run --json

# 2. Run a safe exploratory sweep (safe mode is ON by default for --app-name / --pid)
feeler macos --app-name MyApp --steps 40 --out /tmp/feeler-mac.json --json --fail-on-findings
```

To test a freshly built local binary in isolation, pass `--app-cmd "/path/to/MyApp"`.

### iOS Simulator app (XCUITest)

```bash
# 1. Inspect the live XCUITest tree without tapping (--udid auto-detects the booted Simulator)
feeler ios com.example.myapp --dry-run --json

# 2. Run a safe exploratory sweep (auto-enables & restores Reduce Motion)
feeler ios com.example.myapp --steps 40 --out /tmp/feeler-ios.json --json --fail-on-findings
```

## 3. Reading the JSON output

Every scan emits a JSON object to `stdout` (verbose step logs go to `stderr` when `--json` is set):

```json
{
  "findings_count": 1,
  "mean_unique_states": 24.0,
  "findings": [
    {
      "signature": "pageerror:TypeError: Cannot read properties of null",
      "kind": "pageerror",
      "message": "TypeError: Cannot read properties of null (reading 'focus')",
      "url": "http://127.0.0.1:3000/editor",
      "step_found": 14,
      "episode_found": 1,
      "repro_steps": ["click:TreeSelect", "click:Collapse", "click:id"]
    }
  ]
}
```

Finding `kind` values:
- `pageerror` — uncaught JS exception or unhandled promise rejection
- `console` — `console.error`
- `http5xx` — HTTP 5xx server failure triggered by a UI action
- `crash` — native macOS/iOS process crash (`SIGTRAP`, `SIGABRT`, `SIGSEGV`, etc.)
- `runtime_error` — native Swift/ObjC runtime error on stderr
- `hang` — loading spinner/indicator stuck without progress across repeated `WAIT` steps
- `dead` — enabled button/link that produced zero UI or network effect

## 4. Exit codes

- `0` — scan completed cleanly (no findings, or `--fail-on-*` not set)
- `1` — findings found (`--fail-on-findings`) or regressions found (`--fail-on-regressions`)
- `2` — invalid arguments, missing target process/simulator, or environment setup error

## 5. Safety rules for agents

1. **Always start with `--dry-run --json`** before running against a live user macOS or iOS app to verify you attached to the intended window/bundle.
2. **Keep safe mode enabled** (default for `--app-name`, `--pid`, and `feeler ios`) on any app signed into a real account. Safe mode blocks destructive, billing, auth, restart, share, and external-browser controls. Only pass `--unsafe` on disposable local test builds.
3. **Never parse human tables** — always pass `--json` so `stdout` is strictly valid JSON.
4. **Reproduce before fixing** — use `repro_steps` from a finding to locate the exact handler/component, fix the root cause, then re-run `feeler ... --out after.json` and `feeler compare before.json after.json --json` to prove the bug is gone.

## 6. Contributing missed UI patterns (strictly opt-in)

If `feeler` clearly stalls on an unrecognized UI pattern (or the user asks to contribute one back to `darkbringer1/feeler`), ask the user once for explicit permission before touching GitHub. If they agree, follow `CONTRIBUTING.md`: scrub all proprietary names/URLs/copy into a minimal anonymized synthetic pattern in `feeler/gen_app.py` plus a test in `tests/test_feeler.py` — never submit private app data or binary `.pt` weight files.
