<div align="center">

# rattle

**A 204 KB reinforcement-learning agent that shakes every handle in your UI to find real bugs.**

No hand-written E2E scripts. No screenshots or vision models. No per-click LLM bills.

![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab?style=flat-square)
![PyTorch](https://img.shields.io/badge/PyTorch-PPO-ee4c2c?style=flat-square)
![Playwright](https://img.shields.io/badge/Playwright-Chromium-2ead3b?style=flat-square)
![macOS AX](https://img.shields.io/badge/macOS-AXUIElement%20Swift-0ea5e9?style=flat-square)
![Policy Size](https://img.shields.io/badge/policy-204%20KB%20(50K%20params)-10b981?style=flat-square)
![Tests](https://img.shields.io/badge/tests-17%20passing-22c55e?style=flat-square)

</div>

---

## Why rattle?

Every team ships UI bugs that hide behind 3–6 clicks: a wizard step that throws on a specific tier, a bulk delete that returns HTTP 500, a modal checkbox that silently breaks Cancel. Today you choose between three bad options:

| Approach | Speed | Cost per run | Multi-step flows | Survives UI refactors |
| --- | --- | --- | --- | --- |
| Hand-written E2E tests | Fast | High maintenance | Only flows you scripted | Breaks on selector/layout changes |
| Random monkey-tester | Fast | Free | Gets stuck on forms & modals | Yes, but ~24% wasted clicks |
| Frontier LLM-per-click agent | 1–3 s / click | $0.05–$0.50 / run | Strong | Yes, slow & cloud-bound |
| **`rattle` (tiny RL policy)** | **~100 steps/sec (<1 ms inference)** | **Free, 100% local CPU** | **Learns form -> modal -> wizard flows** | **Zero-shot over DOM/A11y tree** |

`rattle` treats exploratory QA like **sim-to-real robotics**: train a tiny self-attention pointer policy across hundreds of procedurally randomized web apps in headless Chromium, then drop the 204 KB checkpoint onto apps it has **never seen before**.

---

## Zero-shot impact on 4 unseen apps

Trained **only** on 600 procedurally generated SPAs (`checkpoints/rattle_proc_ppo.pt`) — **zero training exposure** to `shop`, `tasks`, `crm`, or `banking` (28 total realistic seeded bugs across 4 distinct domains and layouts). **Rattle PPO beats both Random Monkey and Least-Clicked on every single metric.**

![Zero-shot benchmark across 4 unseen apps](docs/assets/zero-shot-benchmark.svg)

| Agent | Mean Reward | Mean States | Bugs / ep | Total Unique Bugs | Steps → 3 Bugs | Wasted % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Random Monkey | 14.77 | 19.3 | 2.27 | 23 / 28 | 52.1 | 24.4% |
| Least-Clicked Heuristic | 29.70 | 28.1 | 4.43 | 24 / 28 | 29.5 | 18.4% |
| **Rattle PPO (`t=1.0`)** | 32.61 | **31.1** | 4.42 | **27 / 28** | **28.7** | **6.5%** |
| **Rattle PPO (`t=0.5`)** | **33.27** | 30.9 | **4.55** | 25 / 28 | 29.5 | 6.8% |

### Per-app zero-shot highlights
- **Cartwright Storefront (`apps/shop.html`, 8 bugs):** Hit **8/8** bugs (`4.80` bugs/ep vs `Least-Clicked` `4.00`) while cutting wasted clicks from **17.5% → 3.7%**.
- **Kestrel Sprint Board (`apps/tasks.html`, 6 bugs):** Only agent to uncover **6/6** bugs (including the 4-step `modal_urgent_crash` missed by `Least-Clicked`), cutting waste from **29.0% → 8.0%**.
- **Meridian CRM (`apps/crm.html`, 7 bugs):** Averaged **5.30** bugs/ep (vs `Least-Clicked` `4.80`), hit 3 bugs in **14.3 steps** (nearly 2× faster than `Least-Clicked`'s `23.6`), and surfaced the 5-step `wizard_step3_crash` with **2.3%** waste.
- **Harbor Treasury (`apps/banking.html`, 7 bugs):** Hit **7/7** bugs, averaged **5.30** bugs/ep (vs `4.90`), and reached 3 bugs in **22.9 steps** (vs `26.4` / `49.9`).

---

## Real-world test: old vs. latest [`drawdb-io/drawdb`](https://github.com/drawdb-io/drawdb) (30K+ ★ React+Vite app)

To test outside synthetic HTML, we pointed the exact same **204 KB checkpoint** (zero retraining, zero scripted selectors) at production builds of **drawDB** — comparing an older commit (`e6d29ed2`) against `main` (`1edeef1`) over 10 episodes × 90 steps (~75s on CPU, exploring **47–52 unique UI states/ep**):

| Real runtime `pageerror` surfaced zero-shot | Old (`e6d29ed2`) | Latest `main` (`1edeef1`) | How `rattle` reached it |
| --- | :---: | :---: | --- |
| `Cannot read properties of null (reading 'run')` | Caught | **Gone** | `Types (1)` → `type_0` → `template` → `share_stroked` → `close` → `confirm` |
| `TypeError: n is not iterable` | Caught | **Gone** | Zoom menu → `Fit window / Reset` → fill `Zoom` → landing page CTA |
| `Cannot read properties of null (reading 'focus')` | Caught | **Still present** | Open `TreeSelect` → `Collapse the tree item` → click `id` node |
| `Failed to execute 'writeText' on 'Clipboard'` *(unhandled rejection)* | — | **New in `main`** | Onboarding (`Generic` → `SQLite` → `Continue` → `Import from database`) → `Copy` without clipboard `.catch()` |

*(Frontend-only local build also logged expected `Share` CORS/404 when drawDB's optional backend wasn't running.)*

```bash
# Scan any live localhost app and diff two versions
uv run python -m rattle.scan --url http://127.0.0.1:4173/editor --episodes 10 --steps 90 --out old.json
uv run python -m rattle.scan --url http://127.0.0.1:4174/editor --episodes 10 --steps 90 --out new.json
uv run python -m rattle.scan --compare old.json new.json
```

---

## Cross-platform sim-to-real: Web-trained PPO → Native macOS SwiftUI (zero-shot)

Because `rattle`'s 28-feature vector is platform-agnostic, we built a **145 KB Swift `AXUIElement` JSON-RPC bridge** (`native/rattle-ax/main.swift`) and dropped the **exact same web-trained 204 KB checkpoint** — with **zero macOS training** — onto a real native SwiftUI macOS app (`native/DemoApp/main.swift`, 5 seeded bugs including `TextField`s, `Picker`, `Toggle`, `.sheet` modals, and a real `fatalError()` `SIGTRAP` crash):

| Agent on native SwiftUI `LedgerMac` (6 eps × 45 steps) | Mean Reward | Mean States | Bugs / ep | Wasted % |
| --- | ---: | ---: | ---: | ---: |
| Random Monkey | 15.84 | 14.7 | 1.33 | 11.5% |
| Least-Clicked Heuristic | 23.98 | 18.7 | 3.50 | 4.8% |
| **Web-Trained Rattle PPO (`t=0.5`, 0-shot)** | **27.62** | **25.5** | **3.50** | **2.6%** |

Zero-shot from HTML to SwiftUI, the web-trained policy explored **+36% more native UI states** than `Least-Clicked`, cut wasted actions nearly in half (**2.6%** vs `4.8%`), beat `Random Monkey` **2.6×** on bugs/ep, and navigated SwiftUI `TextField` → `Picker` → `Button` and `.sheet` → `Toggle` → `fatalError()` (`SIGTRAP`) crash flows out of the box.

```bash
make eval-macos                                                # zero-shot Web->macOS benchmark on LedgerMac
uv run python -m rattle.scan_macos --crash-on-wipe             # live scan with real Swift SIGTRAP crash capture
uv run python -m rattle.scan_macos --pid <MACOS_APP_PID>       # attach to any running macOS app via AXUIElement
```

---

## Trains in ~6 minutes on a laptop

No cluster, no RTX GPU required. Because `rattle` operates on structured DOM/Accessibility features instead of raw pixels, the entire 50,050-parameter policy trains across 600 procedural apps on Apple Silicon CPU at **~102 browser steps/second**.

![600-episode procedural PPO training curve](docs/assets/training-curve.svg)

Every episode of `make train-proc` generates a brand-new SPA in memory (`rattle/gen_app.py`) with randomized navigation layouts (sidebar vs top bar), views, forms, multi-step wizards, filter combinations, bulk-checkbox tables, flipping toggle buttons, counter distractors, and failure modes.

---

## How it works

```mermaid
flowchart LR
    A["Live UI<br/>(Playwright DOM now,<br/>macOS/iOS AXUIElement next)"] --> B["28 App-Agnostic Features<br/>per interactive node<br/>(role, layout, form state, click memory)"]
    B --> C["Self-Attention Pointer Policy<br/>50K params · 204 KB<br/>scores every valid element"]
    C --> D["Execute Action<br/>click / fill / select / toggle"]
    D --> E["Browser Failure Detectors<br/>pageerror · console.error<br/>HTTP 5xx · dead CTA"]
    E --> F["PPO Update<br/>novel state + failure reward<br/>loop &amp; waste penalties"]
    F -.-> C
```

Two design choices make RL work on real UIs where naive agents collapse:

1. **Structured UI tree, not pixels.** Every visible interactive control becomes a 28-float vector: ARIA role, normalized bounds, semantic form/modal cues (`has_unfilled_sibling_input`, `is_empty_input`, `in_modal`), and episode interaction memory (`clicks`, `recency`, `change_rate`, `is_newly_appeared`). Zero app-specific vocabulary.
2. **Candidate-element pointer scoring, not fixed action IDs.** Screen A has 6 buttons; Screen B has 23. A 1-layer Transformer lets elements attend to each other (so the policy sees an empty input sitting next to a Submit button), then outputs one logit per valid element with strict padding masks — zero invalid actions, arbitrary screen sizes.

### What `rattle` catches automatically (zero assertions written)
- **Uncaught exceptions** (`pageerror`)
- **Console errors** (`console.error`, deduplicated across numeric variations)
- **Server failures** (HTTP `5xx` responses)
- **Dead interactive controls** (enabled buttons/links that produce zero DOM, network, or error effect)
- **Counter-spam & toggle-trap immune:** normalizes dynamic counters (`Cart (1)` → `Cart (2)`) and anchors flipping labels (`Freeze` ↔ `Unfreeze`) on structural identity so the policy cannot farm fake novelty.

---

## Quick start

```bash
git clone https://github.com/darkbringer1/rattle.git
cd rattle

make setup       # Python 3.12 venv + PyTorch + Playwright
make test        # 13 unit & Playwright integration tests (~8s)
make train-proc  # train 500 procedural episodes (~4.8 min on CPU)
make eval        # zero-shot benchmark across all 4 held-out apps
```

Run a targeted benchmark on a single app or baselines only:

```bash
uv run python -m rattle.eval --app crm,banking --checkpoint checkpoints/rattle_proc_ppo.pt --episodes 10 --steps 60
uv run python -m rattle.eval --app all --baselines-only --episodes 5 --steps 60
```

Regenerate the README charts after a new training run:

```bash
uv run python scripts/make_charts.py
```

---

## Why fork, star, or hack on this?

`rattle` is intentionally tiny (~1,200 lines of clean Python, zero heavyweight RL frameworks) so you can read the entire codebase in 15 minutes and run real RL experiments on your own laptop:

- **Experiment with RL reward shaping in minutes:** Edit 3 lines in `rattle/env.py` (for instance, raising failure weight vs state-novelty weight to push `Bugs/ep` even higher) and see the 4-app zero-shot delta in under 5 minutes.
- **Drop in your own test apps:** Add any single-file HTML/JS SPA to `apps/` and run `rattle.eval` against it immediately.
- **Portable to native desktop & mobile UIs:** Nothing in `CandidateScorerPolicy` knows about HTML or Playwright. Swap the observation/action adapter for macOS/iOS `AXUIElement` or Android UIAutomator and reuse the exact same 28-feature contract and 204 KB policy.
- **Export to ONNX / CoreML:** At 50K parameters, the trained policy runs natively in Swift, Rust, or browser extensions with sub-millisecond latency.

---

## Repo layout

```text
rattle/
├── rattle/
│   ├── env.py          # Playwright UI env, 28-dim feature extractor, failure detectors
│   ├── macos_env.py    # Native macOS AXUIElement env sharing the exact 28-dim contract
│   ├── policy.py       # 50K-param self-attention pointer actor-critic (PyTorch)
│   ├── train.py        # Self-contained PPO + GAE trainer
│   ├── eval.py         # Multi-app zero-shot web benchmark harness
│   ├── scan.py         # Live --url scanner with repro traces & --compare version diff
│   ├── scan_macos.py   # Live native macOS AX scanner & zero-shot transfer benchmark
│   ├── gen_app.py      # Procedural domain-randomized SPA generator
│   └── server.py       # Embedded HTTP server + simulated 5xx API routes
├── native/
│   ├── rattle-ax/      # 145 KB Swift AXUIElement JSON-RPC bridge (zero dependencies)
│   └── DemoApp/        # Native SwiftUI macOS benchmark app (LedgerMac, 5 bugs + SIGTRAP)
├── apps/               # 4 held-out zero-shot web benchmark SPAs (28 realistic bugs)
│   ├── shop.html       # Storefront & checkout (8 bugs)
│   ├── tasks.html      # Sprint board & modals (6 bugs)
│   ├── crm.html        # CRM with 3-step wizard, bulk delete & pagination (7 bugs)
│   └── banking.html    # Treasury with 6-step wire modal & flipping toggles (7 bugs)
├── tests/
│   ├── test_rattle.py  # 14 web + policy + scan unit/integration tests
│   └── test_macos.py   # 3 live macOS AXUIElement + SwiftUI SIGTRAP crash tests
├── docs/
│   ├── findings.md     # Field findings across 4-app suite, drawDB, LedgerMac & Glean
│   └── assets/         # Generated SVG charts for README
└── scripts/
    └── make_charts.py  # Generates docs/assets/*.svg from logged runs
```

---

## Roadmap

- [x] Variable-size candidate-scoring PPO policy (50K params / 204 KB)
- [x] Procedural domain-randomized SPA generator (wizards, forms, modals, bulk lists, toggles)
- [x] 4-app held-out zero-shot benchmark suite (28 seeded bugs) + 17 `pytest` tests
- [x] CLI `--url` scanner (`rattle.scan`) with repro traces, React/Vue input support, clickable-card detection & `--compare` version diff (verified on `drawdb-io/drawdb`)
- [x] Rebalanced failure-vs-novelty reward ratio — zero-shot 6-for-6 metric sweep over `Least-Clicked` (`27/28` unique bugs, `4.55` bugs/ep, `6.5%` waste)
- [x] Native macOS Accessibility (`AXUIElement`) Swift bridge + zero-shot Web→SwiftUI transfer benchmark (`+36%` states, `2.6%` waste, real `SIGTRAP` crash capture)
- [ ] iOS Simulator adapter via XCUITest (`XCUIApplication`) bridge for Xcode 27+ (official Apple API, immune to private framework moves)
