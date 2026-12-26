# rattle

RL exploratory UI bug-hunter. Instead of scripted E2E tests or slow LLM-per-click loops, a small candidate-scoring policy reads structured DOM/Accessibility element features and learns to explore multi-step UI flows and surface real failures (uncaught exceptions, console errors, HTTP 5xx responses, dead controls).

v0 uses Playwright headless Chromium for fast iteration on Apple Silicon, with a held-out app (`apps/tasks.html`) to test zero-shot generalization before porting the same observation/action contract to macOS/iOS Accessibility trees.

## Quick start

```bash
make setup
make test         # 13 unit + Playwright integration tests
make train-proc   # train on 500 domain-randomized procedural SPAs
make eval         # zero-shot benchmark on 4 unseen apps (28 seeded bugs)
```

## Zero-shot benchmark (4 unseen apps, 28 total seeded bugs, 10 eps × 60 steps each)

Trained **only** on 500 procedurally generated apps (`checkpoints/rattle_proc_ppo.pt`, 204.7 KB) — zero exposure to `shop`, `tasks`, `crm`, or `banking`.

| Agent | Mean Reward | Mean States | Bugs / ep | Total Unique Bugs | Steps → 3 Bugs | Wasted % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Random Monkey | 22.53 | 19.3 | 2.27 | 23 / 28 | 52.1 | 24.4% |
| Least-Clicked | 38.98 | 28.1 | **4.43** | 24 / 28 | **29.5** | 18.4% |
| **Rattle PPO (t=1.0)** | **42.19** | **31.0** | 3.90 | **26 / 28** | 36.3 | 10.2% |
| Rattle PPO (t=0.5) | 41.19 | 30.8 | 3.50 | 24 / 28 | 37.6 | **8.2%** |
| Rattle PPO (greedy) | 41.03 | 30.8 | 3.50 | 14 / 28 | 34.8 | 10.0% |

Per-app highlights:
- `shop` (8 bugs): PPO wasted `2.5%` vs `Least-Clicked` `17.5%` and found `negative_qty_invariant` (missed by both baselines).
- `tasks` (6 bugs): PPO was the only agent to hit `6/6` (including 4-step `modal_urgent_crash`, missed by `Least-Clicked`).
- `crm` (7 bugs): PPO hit `6/7` including the 5-step `wizard_step3_crash` (`Least-Clicked` missed it, `5/7`) and reached 3 bugs faster (`19.0–21.6` vs `23.6` steps).
- `banking` (7 bugs): PPO reached 3 bugs in `16.0–22.1` steps vs `Least-Clicked` `26.4` and `Random` `49.9`.
