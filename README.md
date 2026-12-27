<div align="center">

# feeler

**A 205 KB reinforcement-learning agent that feels its way through any UI to find real bugs.**

No hand-written E2E scripts. No screenshots or vision models. No per-click LLM bills.

![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab?style=flat-square)
![PyTorch](https://img.shields.io/badge/PyTorch-PPO-ee4c2c?style=flat-square)
![Playwright](https://img.shields.io/badge/Playwright-Chromium-2ead3b?style=flat-square)
![macOS AX](https://img.shields.io/badge/macOS-AXUIElement-0ea5e9?style=flat-square)
![iOS XCUITest](https://img.shields.io/badge/iOS-XCUITest%20Simulator-6366f1?style=flat-square)
![Policy Size](https://img.shields.io/badge/policy-205%20KB%20(50K%20params)-10b981?style=flat-square)
![Tests](https://img.shields.io/badge/tests-23%20passing-22c55e?style=flat-square)

<sub>Built by <a href="https://dogukaan.dev/">Doğukaan Kılıçarslan</a> · Field-tested live on <a href="https://glean.dogukaan.dev/?ref=feeler">Glean</a> (<a href="https://apps.apple.com/app/id6795290477?ct=feeler-readme&mt=8">App Store</a>)</sub>

</div>

---

## Why feeler?

Every team ships UI bugs that hide behind 3–6 clicks: a wizard step that throws on a specific tier, a bulk delete that returns HTTP 500, a modal checkbox that silently breaks Cancel. Today you choose between three bad options:

| Approach | Speed | Cost per run | Multi-step flows | Survives UI refactors |
| --- | --- | --- | --- | --- |
| Hand-written E2E tests | Fast | High maintenance | Only flows you scripted | Breaks on selector/layout changes |
| Random monkey-tester | Fast | Free | Gets stuck on forms & modals | Yes, but ~24% wasted clicks |
| Frontier LLM-per-click agent | 1–3 s / click | $0.05–$0.50 / run | Strong | Yes, slow & cloud-bound |
| **`feeler` (tiny RL policy)** | **~100 steps/sec (<1 ms inference)** | **Free, 100% local CPU** | **Learns form -> modal -> wizard flows** | **Zero-shot over DOM/A11y tree** |

`feeler` treats exploratory QA like **sim-to-real robotics**: train a tiny self-attention pointer policy across hundreds of procedurally randomized web apps in headless Chromium, then drop the 205 KB checkpoint onto apps it has **never seen before**.

---

## Zero-shot impact on 5 unseen apps (34 seeded bugs)

Trained **only** on 700 procedurally generated SPAs (`checkpoints/feeler_proc_ppo.pt`, 205.7 KB, 32 features) — **zero training exposure** to `shop`, `tasks`, `crm`, `banking`, or `async_app` (34 realistic seeded bugs including async loading spinners, infinite hangs, disabled-until-ready tiles, detail `More` menus, and below-the-fold scroll controls). **Feeler PPO sweeps both Random Monkey and Least-Clicked on every single metric.**

![Zero-shot benchmark across 5 unseen apps](docs/assets/zero-shot-benchmark.svg)

| Agent | Mean Reward | Mean States | Bugs / ep | Total Unique Bugs | Steps → 3 Bugs | Wasted % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Random Monkey | 12.17 | 16.9 | 2.28 | 29 / 34 | 52.4 | 31.7% |
| Least-Clicked Heuristic | 26.29 | 24.7 | 4.38 | 30 / 34 | 29.1 | 28.2% |
| **Feeler PPO (`t=1.0`)** | 32.27 | **27.6** | 4.92 | **32 / 34** | 22.6 | 19.4% |
| **Feeler PPO (`t=0.5`)** | 32.23 | 26.5 | 4.96 | 30 / 34 | 24.3 | 15.9% |
| **Feeler PPO (`greedy`)** | **33.02** | 24.8 | **5.20** | 26 / 34 | **19.6** | **11.8%** |

### Per-app zero-shot highlights
- **Pulse Ops Async Console (`apps/async_app.html`, 6 edge-case bugs):** `Least-Clicked` choked on spinners & scrolling (`3.00` bugs/ep, `4/6` union, `76.8%` wasted). **Feeler PPO** hit **6/6** bugs (`t=1.0`/`t=0.5`), averaged **5.00** bugs/ep greedy (**+67%**), reached 3 bugs in **14.0 steps** (vs `30.4`), and cut waste **5.5×** (`76.8% → 14.0%`).
- **Cartwright Storefront (`apps/shop.html`, 8 bugs):** Averaged **5.10** bugs/ep (vs `Least-Clicked` `4.30`), explored `35.5` states (vs `28.3`), and cut waste to **4.3–6.5%**.
- **Kestrel Sprint Board (`apps/tasks.html`, 6 bugs):** Only agent to hit **6/6** bugs (`4.70–5.00` bugs/ep vs `4.30`), cutting steps-to-3-bugs from **33.4 → 20.0**.
- **Meridian CRM (`apps/crm.html`, 7 bugs):** Reached 3 bugs in **18.0–18.6 steps** (vs `20.9` / `53.2`) with `40.41` reward (vs `36.76`).
- **Harbor Treasury (`apps/banking.html`, 7 bugs):** Hit **7/7** bugs, averaged **5.40–6.00** bugs/ep (vs `4.90`), and reached 3 bugs in **14.0 steps** (vs `20.9` / `49.9`).

---

## Real-world runs (one 205 KB web-trained policy across Web · macOS · iOS)

Every result below used the **exact same 205 KB web-trained checkpoint** (`checkpoints/feeler_proc_ppo.pt`), trained exclusively on synthetic procedural HTML pages — **zero retraining and zero hand-written selectors** on any target app. Full logs live in [docs/findings.md](docs/findings.md).

### 1. Real-world Web: old vs. latest [`drawdb-io/drawdb`](https://github.com/drawdb-io/drawdb) (30K+ ★ React+Vite app)

Production builds of **drawDB** compared at an older commit (`e6d29ed2`) vs. latest `main` (`1edeef1`), 10 episodes × 90 steps (~75s on CPU, **47–52 unique UI states/ep**):

| Real runtime `pageerror` surfaced zero-shot | Old (`e6d29ed2`) | Latest `main` (`1edeef1`) | Repro path `feeler` discovered |
| --- | :---: | :---: | --- |
| `Cannot read properties of null (reading 'run')` | Caught | **Gone** | `Types (1)` → `type_0` → `template` → `share_stroked` → `close` → `confirm` |
| `TypeError: n is not iterable` | Caught | **Gone** | Zoom menu → `Fit window / Reset` → fill `Zoom` → landing CTA |
| `Cannot read properties of null (reading 'focus')` | Caught | **Still present** | Open `TreeSelect` → `Collapse the tree item` → click `id` node |
| `Failed to execute 'writeText' on 'Clipboard'` *(unhandled rejection)* | — | **New in `main`** | Onboarding (`Generic` → `SQLite` → `Continue` → `Import from database`) → `Copy` without `.catch()` |

*(Frontend-only local build also logged expected `Share` CORS/404 when drawDB's optional backend wasn't running.)*

```bash
uv run python -m feeler.scan --url http://127.0.0.1:4173/editor --episodes 10 --steps 90 --out old.json
uv run python -m feeler.scan --url http://127.0.0.1:4174/editor --episodes 10 --steps 90 --out new.json
uv run python -m feeler.scan --compare old.json new.json
```

### 2. Real-world macOS & iOS: [Glean](https://glean.dogukaan.dev/?ref=feeler) (iPhone, iPad & Mac)

**[Glean](https://glean.dogukaan.dev/?ref=feeler)** ([Download on the App Store](https://apps.apple.com/app/id6795290477?ct=feeler-readme&mt=8)) is an independent SwiftUI visual-memory & bookmark app for iPhone, iPad, and Mac — save any reel, video, article, or link and find it later by what it was about. We ran `feeler` zero-shot with `--safe` mode (blocking destructive, billing, auth, restart, and external links) against real production builds of **Glean for Mac** (Mac Catalyst via our 145 KB Swift `AXUIElement` bridge) and **Glean for iOS** (via our official Apple `XCUITest` HTTP bridge on `iPhone 17 Pro` Simulator, iOS 27):

| Platform | Adapter | Run | Coverage | Real UI findings surfaced zero-shot |
| --- | --- | --- | --- | --- |
| **macOS** (Mac Catalyst) | `native/feeler-ax` (`AXUIElement`) | 40–46 actions in **7–8s** | Up to **26 unique states** across all 5 tabs, `More` menu (`Bu aygıtta özetle`, `Sayfayı Glean'de oku`), and `Search` | Caught dead iOS-on-Mac `Dismiss keyboard` (`glean.keyboard.dismiss`); `Kapat` on Reader sheet reproducibly needed 5 clicks to dismiss; focusing `Search` field hid tab/cancel controls from AX (`elems: 6 → 1`) |
| **iOS Simulator** (`iPhone 17 Pro`, Reduce Motion) | `native/feeler-ios` (`XCUITest`) | 40 taps in **52.7s** (`1.31s/tap`) | **29 unique states** (**72.5% novelty**) across `Explore`, `See all`, `Capture` (`Paste`), `Settings` (themes, tiers, paywall, `English`↔`Türkçe`), `Unsorted`, `More` → `Read page in Glean` → `Close` | Reproduced `Bu kaydı incelendi olarak işaretle` and `Refresh subscription` (`arrow.clockwise`) no-ops; surfaced mixed TR/EN UI (`Unsorted` vs `Ayrılmamış` + untranslated tabs/buttons) after toggling language and tapping `Sonra`/`Later`; zero crashes |

```bash
# macOS (attaches safely to any running macOS or iPad-on-Mac app)
uv run python -m feeler.scan_macos --pid $(pgrep -x Glean | head -n 1) --safe --verbose

# iOS Simulator (official Apple XCUITest bridge — works on Xcode 26/27, zero private frameworks)
uv run python -m feeler.scan_ios --bundle-id com.dogukaank.glean --udid <BOOTED_SIM_UDID> --verbose
```

### 3. Cross-platform sim-to-real benchmark: Web PPO → Native macOS SwiftUI (`LedgerMac`)

Controlled benchmark dropping the **web-trained 204 KB checkpoint** (zero macOS training) onto a native SwiftUI app (`native/DemoApp/main.swift`, 5 seeded bugs including `TextField`s, `Picker`, `Toggle`, `.sheet`, and a real `fatalError()` `SIGTRAP` crash):

| Agent on native SwiftUI `LedgerMac` (6 eps × 45 steps) | Mean Reward | Mean States | Bugs / ep | Wasted % |
| --- | ---: | ---: | ---: | ---: |
| Random Monkey | 15.84 | 14.7 | 1.33 | 11.5% |
| Least-Clicked Heuristic | 23.98 | 18.7 | 3.50 | 4.8% |
| **Web-Trained Feeler PPO (`t=0.5`, 0-shot)** | **27.62** | **25.5** | **3.50** | **2.6%** |

Zero-shot from HTML to SwiftUI, the web-trained policy explored **+36% more native UI states** than `Least-Clicked`, cut wasted actions nearly in half (**2.6%** vs `4.8%`), beat `Random Monkey` **2.6×** on bugs/ep, and triggered the real Swift `fatalError()` (`SIGTRAP`) in **7 steps** (4.0s).

```bash
make eval-macos                                          # zero-shot Web->macOS benchmark on LedgerMac
uv run python -m feeler.scan_macos --crash-on-wipe       # live scan with real Swift SIGTRAP crash capture
```

---

## Trains on a laptop CPU (700 procedural apps)

No cluster, no RTX GPU required. Because `feeler` operates on 32 structured UI features instead of raw pixels, the 50,306-parameter v2 policy trains across 700 procedural SPAs (including real async loading delays, infinite spinners, disabled gates, detail menus, and scrollable footers) in ~11.6 minutes on Apple Silicon CPU.

![700-episode procedural PPO training curve](docs/assets/training-curve.svg)

Every episode of `make train-proc` generates a brand-new SPA in memory (`feeler/gen_app.py`) with randomized navigation layouts (sidebar vs top bar), views, forms, multi-step wizards, filter combinations, bulk-checkbox tables, flipping toggle buttons, counter distractors, and failure modes.

---

## How it works

```mermaid
flowchart LR
    A["Live UI<br/>(Playwright DOM ·<br/>macOS AXUIElement ·<br/>iOS XCUITest)"] --> B["32 App-Agnostic Features<br/>per candidate node<br/>(role, layout, form/loading/scroll state, click memory)"]
    B --> C["Self-Attention Pointer Policy<br/>50K params · 205 KB<br/>scores elements + WAIT + SCROLL"]
    C --> D["Execute Action<br/>click / fill / select / WAIT / SCROLL"]
    D --> E["Browser &amp; Native Detectors<br/>pageerror · console.error · HTTP 5xx<br/>infinite spinner hang · dead CTA · crash"]
    E --> F["PPO Update<br/>novel state + failure reward<br/>loop &amp; waste penalties"]
    F -.-> C
```

Two design choices make RL work on real UIs where naive agents collapse:

1. **Structured UI tree, not pixels.** Every visible interactive control becomes a 32-float vector: ARIA role, normalized bounds, semantic form/modal/loading/scroll cues (`has_unfilled_sibling_input`, `is_empty_input`, `in_modal`, `screen_is_loading`, `screen_can_scroll`), and episode interaction memory (`clicks`, `recency`, `change_rate`, `is_newly_appeared`). Zero app-specific vocabulary.
2. **Candidate-element pointer scoring, not fixed action IDs.** Screen A has 6 buttons; Screen B has 23. A 1-layer Transformer lets elements attend to each other (so the policy sees an empty input sitting next to a Submit button), then outputs one logit per valid element with strict padding masks — zero invalid actions, arbitrary screen sizes.

### What `feeler` catches automatically (zero assertions written)
- **Uncaught exceptions** (`pageerror`)
- **Console errors** (`console.error`, deduplicated across numeric variations)
- **Server failures** (HTTP `5xx` responses)
- **Dead interactive controls** (enabled buttons/links that produce zero DOM, network, or error effect)
- **Counter-spam & toggle-trap immune:** normalizes dynamic counters (`Cart (1)` → `Cart (2)`) and anchors flipping labels (`Freeze` ↔ `Unfreeze`) on structural identity so the policy cannot farm fake novelty.

---

## CLI & AI Agents

`feeler` ships with its **205 KB pretrained v2 policy bundled inside the package** (`feeler/weights/feeler_v2.pt`), so humans and AI coding agents can run it immediately against any app from any directory — zero training required.

### Install the CLI

```bash
# macOS (Homebrew — includes bundled 205 KB weights + precompiled macOS AX bridge)
brew install darkbringer1/tap/feeler
feeler setup   # installs headless Chromium for web scanning (optional if Chrome is installed)

# Or via uv from anywhere
uv tool install git+https://github.com/darkbringer1/feeler

# Or from a local clone
git clone https://github.com/darkbringer1/feeler.git && cd feeler
make setup
```

### Run from the terminal (or inside an AI agent loop)

```bash
# 1. Check weights, Playwright, macOS AX, and booted iOS Simulators
feeler doctor --json

# 2. Scan a local web app (pure JSON stdout + exit code 1 if bugs found)
feeler web http://127.0.0.1:3000 --episodes 3 --steps 60 --out before.json --json --fail-on-findings

# 3. Scan a native macOS app (safe mode ON by default for live apps)
feeler macos --app-name MyApp --dry-run --json
feeler macos --app-name MyApp --steps 40 --json --fail-on-findings

# 4. Scan an iOS Simulator app (auto-detects booted Simulator UDID + Reduce Motion)
feeler ios com.example.myapp --steps 40 --json --fail-on-findings

# 5. Diff before vs after a fix (exit code 1 only on new regressions)
feeler compare before.json after.json --json --fail-on-regressions
```

### Give `feeler` to your AI coding agent

This repo includes ready-to-use agent instructions following the standard Agent Skills format:

- **[skills/feeler/SKILL.md](skills/feeler/SKILL.md)** — Drop-in skill for Claude Code, Codex, Cursor, and Antigravity (`feeler doctor` → `--dry-run` → `--json` → read `repro_steps` → fix → `feeler compare`).
- **[AGENTS.md](AGENTS.md)** — Repo-level operating contract and JSON stdout / exit-code conventions (`0` clean, `1` findings/regressions with `--fail-on-*`, `2` environment/usage error).
- **[CONTRIBUTING.md](CONTRIBUTING.md)** — How humans or AI agents can contribute anonymized synthetic UI patterns (never private app data or binary `.pt` weights).

Copy `skills/feeler/` into your agent's skills folder (for example `~/.agents/skills/feeler/` or `~/.claude/skills/feeler/`), and your agent can autonomously shake down UI changes after every edit without burning tokens on screenshots.

---

## Development & benchmarks

```bash
git clone https://github.com/darkbringer1/feeler.git
cd feeler

make setup       # Python 3.12 venv + PyTorch + Playwright
make test        # 23 unit, CLI, Playwright & macOS AX integration tests
make train-proc  # train 700 procedural episodes (~11.6 min on CPU)
make eval        # zero-shot benchmark across all 5 held-out apps
```

Run a targeted benchmark on a single app or baselines only:

```bash
feeler eval --app crm,banking --checkpoint checkpoints/feeler_proc_ppo.pt --episodes 10 --steps 60
feeler eval --app all --baselines-only --episodes 5 --steps 60
```

Regenerate the README charts after a new training run:

```bash
uv run python scripts/make_charts.py
```

---

## Why fork, star, or hack on this?

`feeler` is intentionally tiny (~1,200 lines of clean Python, zero heavyweight RL frameworks) so you can read the entire codebase in 15 minutes and run real RL experiments on your own laptop:

- **Experiment with RL reward shaping in minutes:** Edit 3 lines in `feeler/env.py` (for instance, raising failure weight vs state-novelty weight to push `Bugs/ep` even higher) and see the 4-app zero-shot delta in under 5 minutes.
- **Drop in your own test apps:** Add any single-file HTML/JS SPA to `apps/` and run `feeler.eval` against it immediately.
- **Portable to native desktop & mobile UIs:** Nothing in `CandidateScorerPolicy` knows about HTML or Playwright. Swap the observation/action adapter for macOS `AXUIElement`, iOS `XCUITest`, or Android UIAutomator and reuse the exact same 32-feature contract and 205 KB policy.
- **Export to ONNX / CoreML:** At 50K parameters, the trained policy runs natively in Swift, Rust, or browser extensions with sub-millisecond latency.

---

## Repo layout

```text
feeler/
├── feeler/
│   ├── cli.py          # Unified agent-ready CLI (`feeler web|macos|ios|compare|doctor`)
│   ├── env.py          # Playwright UI env, 32-dim feature extractor, failure detectors
│   ├── macos_env.py    # Native macOS AXUIElement env sharing the exact 32-dim contract
│   ├── ios_env.py      # Native iOS Simulator XCUITest env sharing the same 32-dim contract
│   ├── policy.py       # 50K-param self-attention pointer actor-critic (PyTorch)
│   ├── weights/        # Bundled 205 KB pretrained v2 checkpoint (`feeler_v2.pt`)
│   ├── train.py        # Self-contained PPO + GAE trainer
│   ├── eval.py         # Multi-app zero-shot web benchmark harness
│   ├── scan.py         # Live --url scanner with repro traces & --compare version diff
│   ├── scan_macos.py   # Live native macOS AX scanner & zero-shot transfer benchmark
│   ├── scan_ios.py     # Live iOS Simulator XCUITest scanner
│   ├── gen_app.py      # Procedural domain-randomized SPA generator
│   └── server.py       # Embedded HTTP server + simulated 5xx API routes
├── skills/feeler/
│   └── SKILL.md        # Drop-in Agent Skill for Claude Code, Codex, Cursor & Antigravity
├── AGENTS.md           # Agent operating guide & JSON/exit-code contract
├── native/
│   ├── feeler-ax/      # 145 KB Swift AXUIElement JSON-RPC bridge (zero dependencies)
│   ├── feeler-ios/     # Official Apple XCUITest HTTP/JSON bridge (XcodeGen project.yml)
│   └── DemoApp/        # Native SwiftUI macOS benchmark app (LedgerMac, 5 bugs + SIGTRAP)
├── apps/               # 5 held-out zero-shot web benchmark SPAs (34 realistic bugs)
│   ├── shop.html       # Storefront & checkout (8 bugs)
│   ├── tasks.html      # Sprint board & modals (6 bugs)
│   ├── crm.html        # CRM with 3-step wizard, bulk delete & pagination (7 bugs)
│   ├── banking.html    # Treasury with 6-step wire modal & flipping toggles (7 bugs)
│   └── async_app.html  # Pulse Ops: async spinners, hangs, disabled tiles, scroll & menus (6 bugs)
├── tests/
│   ├── test_feeler.py  # 20 web + policy + CLI + WAIT/SCROLL/hang tests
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
- [x] CLI `--url` scanner (`feeler.scan`) with repro traces, React/Vue input support, clickable-card detection & `--compare` version diff (verified on `drawdb-io/drawdb`)
- [x] Rebalanced failure-vs-novelty reward ratio — zero-shot 6-for-6 metric sweep over `Least-Clicked` (`27/28` unique bugs, `4.55` bugs/ep, `6.5%` waste)
- [x] Native macOS Accessibility (`AXUIElement`) Swift bridge + zero-shot Web→SwiftUI transfer benchmark (`+36%` states, `2.6%` waste, real `SIGTRAP` crash capture)
- [x] Official Apple XCUITest (`XCUIApplication`) iOS Simulator HTTP bridge — verified zero-shot on Glean iOS (`iPhone 17 Pro`, 16 unique screens in 20 taps, 80% novelty)
- [x] v2 edge-case upgrade: learned `WAIT` & `SCROLL_DOWN` actions, `is_loading` detection across Web/macOS/iOS, infinite-spinner hang detection, disabled-gate & menu training (`32/34` bugs, `5.20` bugs/ep greedy across 5 unseen apps)
- [x] Unified agent-ready `feeler` CLI (`web`, `macos`, `ios`, `compare`, `doctor`) with bundled 205 KB weights, pure `--json` stdout, semantic exit codes & drop-in [skills/feeler/SKILL.md](skills/feeler/SKILL.md)
- [ ] Optional on-device CoreML / ONNX export for running the 205 KB policy directly inside Xcode UI tests without Python

---

## Built by Doğukaan Kılıçarslan

Independent iOS & macOS developer building small, focused tools and apps — **[dogukaan.dev](https://dogukaan.dev/)** · **[X](https://x.com/dogukaank_)** · **[LinkedIn](https://www.linkedin.com/in/dogukaan-kilicarslan)** · **[GitHub](https://github.com/darkbringer1)**

- **[Glean](https://glean.dogukaan.dev/?ref=feeler)** ([App Store](https://apps.apple.com/app/id6795290477?ct=feeler-readme&mt=8)) — Save any reel, video, article, or link from any app and find it later by what it was about *(iPhone, iPad & Mac · free for 100 saves)*.
- **[Zerre](https://zerre.dogukaan.dev/)** — A tiny pixel companion for your Mac that reacts to your coding agent & commits, keeps your notes, and sits beside you in focus blocks.
- **[MenuUtils](https://menuutils.dogukaan.dev/)** — A modular menu-bar toolkit for macOS.
