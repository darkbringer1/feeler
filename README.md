# rattle

RL exploratory UI bug-hunter. Instead of scripted E2E tests or slow LLM-per-click loops, a small candidate-scoring policy reads structured DOM/Accessibility element features and learns to explore multi-step UI flows and surface real failures (uncaught exceptions, console errors, HTTP 5xx responses, dead controls).

v0 uses Playwright headless Chromium for fast iteration on Apple Silicon, with a held-out app (`apps/tasks.html`) to test zero-shot generalization before porting the same observation/action contract to macOS/iOS Accessibility trees.

## Quick start

```bash
make setup
make train
make eval
```
