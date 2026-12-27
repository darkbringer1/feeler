# AGENTS.md — Working with `feeler`

This repository provides **`feeler`**, a 205 KB PyTorch PPO exploratory UI bug-hunter with a unified CLI (`feeler`) and bundled weights (`feeler/weights/feeler_v2.pt`).

## Using `feeler` as an AI agent tool

For the complete agent runbook (command recipes, JSON schema, exit codes, and safety guardrails), read [skills/feeler/SKILL.md](skills/feeler/SKILL.md).

Quick reference:

```bash
feeler doctor --json
feeler web http://127.0.0.1:3000 --episodes 3 --steps 60 --json --fail-on-findings
feeler macos --app-name MyApp --dry-run --json
feeler ios com.example.app --steps 40 --json
feeler compare before.json after.json --json --fail-on-regressions
```

## Developing inside this repository

- **Run tests:** `uv run pytest -q` (runs all unit, Playwright, CLI, and live macOS AX tests).
- **Feature contract:** All three adapters (`feeler/env.py`, `feeler/macos_env.py`, `feeler/ios_env.py`) MUST emit the exact same `FEATURE_DIM = 32` float vector per element so the single 205 KB policy transfers zero-shot across Web, macOS, and iOS.
- **Bundled weights:** `feeler/weights/feeler_v2.pt` is committed so `feeler` works out of the box when installed globally (`uv tool install`). Only replace it after verifying improvements on `uv run python -m feeler.eval --app all`.
- **Native bridges:**
  - macOS: `native/feeler-ax/main.swift` compiles automatically via `ensure_native_binaries()` on macOS.
  - iOS: `native/feeler-ios/project.yml` generates `FeelerIOSRunner.xcodeproj` via `xcodegen`.
- **JSON stdout discipline:** When `--json` is passed to any `feeler` subcommand, `stdout` MUST contain only valid JSON; route any `--verbose` or diagnostic messages to `stderr`.
