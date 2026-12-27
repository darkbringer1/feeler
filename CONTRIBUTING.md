# Contributing to `feeler`

The fastest way to make `feeler` smarter for everyone is to contribute **new anonymized UI edge-case patterns** — not private app traces or binary model checkpoints.

## What to contribute

1. **Procedural training patterns** in [`feeler/gen_app.py`](feeler/gen_app.py) — small, self-contained HTML/JS patterns that `feeler` currently stalls on or misses (for example: nested popovers, drag/reorder gates, date pickers, confirmation dialogs, virtualized lists).
2. **Held-out benchmark scenarios** in [`apps/`](apps/) + a deterministic regression test in [`tests/test_feeler.py`](tests/test_feeler.py).
3. **Adapter fixes** for Playwright (`feeler/env.py`), macOS `AXUIElement` (`native/feeler-ax/main.swift`, `feeler/macos_env.py`), or iOS `XCUITest` (`native/feeler-ios/`, `feeler/ios_env.py`).

## What *not* to PR

- **No binary `.pt` checkpoints** (`feeler/weights/feeler_v2.pt` is retrained centrally from `feeler/gen_app.py` and verified against `feeler eval --app all` before release).
- **No private URLs, credentials, proprietary copy, or user data** — scrub every pattern down to minimal synthetic HTML/JS.

## Submitting a pattern (human or AI agent)

1. Turn the missed UI behavior into a minimal, anonymized synthetic pattern in `feeler/gen_app.py` (or a small test fixture).
2. Add a test in `tests/test_feeler.py` that exercises the pattern.
3. Verify locally:
   ```bash
   uv run pytest -q
   ```
4. Open a PR describing the UI pattern and why `feeler` struggled on it.
