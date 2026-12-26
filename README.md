# rattle

RL exploratory UI bug-hunter. Instead of scripted E2E tests or slow LLM-per-click loops, a small candidate-scoring policy reads structured DOM/Accessibility element features and learns to explore multi-step UI flows and surface real failures (uncaught exceptions, console errors, HTTP 5xx responses, dead controls).

v0 uses Playwright headless Chromium for fast iteration on Apple Silicon, with a held-out app (`apps/tasks.html`) to test zero-shot generalization before porting the same observation/action contract to macOS/iOS Accessibility trees.

## Quick start

```bash
make setup
make train-proc   # train on 300 domain-randomized procedural SPAs
make eval         # zero-shot benchmark on unseen apps/shop.html and apps/tasks.html
```

## Latest zero-shot benchmark (204 KB PPO trained only on procedural apps)

| Unseen App | Agent | Reward | States | Bugs / ep | Wasted % | Unique Bugs (union) |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| `shop` (8 bugs) | Random Monkey | 23.43 | 21.4 | 2.00 | 23.7% | 5 / 8 |
| `shop` (8 bugs) | Least-Clicked | 45.22 | 31.9 | 4.50 | 10.0% | 8 / 8 |
| `shop` (8 bugs) | Rattle PPO (greedy) | **47.77** | 34.0 | **5.00** | **3.3%** | 5 / 8 every run |
| `shop` (8 bugs) | Rattle PPO (t=1.0) | 45.38 | **34.4** | 4.00 | 7.3% | **8 / 8** |
| `tasks` (6 bugs) | Random Monkey | 23.37 | 20.2 | 2.40 | 27.3% | 5 / 6 |
| `tasks` (6 bugs) | Least-Clicked | 37.65 | 25.9 | **4.50** | 11.5% | 5 / 6 |
| `tasks` (6 bugs) | Rattle PPO (t=1.0) | 36.88 | **28.8** | 3.30 | **9.0%** | **6 / 6** |
