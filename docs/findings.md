# Field Findings & Experiment Log

Concrete results, bugs caught, and engineering lessons from testing `rattle` on synthetic benchmarks, real open-source web apps, and native macOS/iPad-on-Mac apps.

---

## 1. Zero-Shot Synthetic Web Benchmark (4 Unseen Apps, 28 Seeded Bugs)

- **Checkpoint:** `checkpoints/rattle_proc_ppo.pt` (50,050 params, 204.7 KB), trained exclusively on 600 procedurally generated SPAs (`rattle/gen_app.py`) in 5.9 minutes on Apple Silicon CPU (~102 Playwright steps/sec). Zero exposure to `shop`, `tasks`, `crm`, or `banking`.
- **Key lesson #1 — Reward hacking:** Before digit-normalizing both `bodyText` and element signatures (`Cart (1)` → `Cart (2)`), greedy PPO discovered it could smash `Add to Cart` 60 times to farm `+1.0` novel-state bonuses. Normalizing positive integers (`#`) in `domDigest` and `elem.sig` (while keeping `rawDigest` unnormalized for dead-control detection) sealed the loophole completely.
- **Key lesson #2 — Reward ratio:** At `new_state=+1.0` vs `failure=+3.0`, PPO beat `Least-Clicked` on total unique bugs (`26/28`) and waste (`8.2%`) but trailed on single-episode `Bugs/ep` (`3.90` vs `4.43`) because safe state flips contributed ~31 pts/ep vs ~12 pts/ep for bugs. Rebalancing to `new_state=+0.35` and real `failure=+5.0` flipped every metric in PPO's favor:

| Agent | Mean Reward | Mean States | Bugs / ep | Unique Bugs | Steps → 3 Bugs | Wasted % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Random Monkey | 14.77 | 19.3 | 2.27 | 23 / 28 | 52.1 | 24.4% |
| Least-Clicked | 29.70 | 28.1 | 4.43 | 24 / 28 | 29.5 | 18.4% |
| **Rattle PPO (`t=1.0`)** | 32.61 | **31.1** | 4.42 | **27 / 28** | **28.7** | **6.5%** |
| **Rattle PPO (`t=0.5`)** | **33.27** | 30.9 | **4.55** | 25 / 28 | 29.5 | 6.8% |

---

## 2. Real-World Web Test: `drawdb-io/drawdb` (30K+ ★ React+Vite SPA)

Ran the exact same 204 KB checkpoint zero-shot on production builds of **drawDB** — old commit `e6d29ed2` vs. latest `main` (`1edeef1`), 10 episodes × 90 steps (~75s on CPU, 47.4–51.8 unique UI states/ep).

### Real-SPA adapter lessons caught immediately
1. **Empty `role="dialog"` portals:** Semi-UI mounts empty/hidden dialog portals; modal detection must require visible, enabled interactive children inside a dialog before locking root scope.
2. **Non-semantic clickable cards:** Real React/Vue apps attach `onClick` to `cursor: pointer` `<div>` tiles (such as drawDB's onboarding database picker). Adding a `cursor: pointer` fallback increased detected controls on `/editor` from `0` to `46`.
3. **`networkidle` hangs on real SPAs:** Replaced with `domcontentloaded` + `wait_for_selector` hydration wait.
4. **React controlled inputs:** Require invoking `HTMLInputElement.prototype.value`'s native setter before dispatching `input`/`change`.

### Real runtime `pageerror` crashes surfaced
- `Cannot read properties of null (reading 'run')` — caught on `e6d29ed2` (`Types (1)` → `type_0` → `template` → `share_stroked` → `close` → `confirm`), **gone on `1edeef1`**.
- `TypeError: n is not iterable` — caught on `e6d29ed2` (Zoom menu → `Fit window / Reset` → fill `Zoom` → landing CTA), **gone on `1edeef1`**.
- `Cannot read properties of null (reading 'focus')` — caught on **both `e6d29ed2` and latest `main` (`1edeef1`)** via `TreeSelect` → `Collapse the tree item` → click `id`.
- `Failed to execute 'writeText' on 'Clipboard'` — unhandled rejection on latest `main` (`1edeef1`) via onboarding (`Generic` → `SQLite` → `Continue` → `Import from database`) → `Copy` without a `.catch()` handler.

---

## 3. Cross-Platform Sim-to-Real: Web PPO → Native macOS SwiftUI (`LedgerMac`)

Built a 145 KB zero-dependency Swift `AXUIElement` JSON-RPC bridge (`native/rattle-ax/main.swift`) emitting the exact same 28-feature vector as Playwright. Dropped the **web-trained 204 KB checkpoint** (zero macOS retraining) onto a native SwiftUI app (`native/DemoApp/main.swift`, 5 seeded bugs across `TextField`, `Picker`, `Toggle`, `.sheet`, and `fatalError()` `SIGTRAP`):

| Agent (6 eps × 45 steps) | Mean Reward | Mean States | Bugs / ep | Wasted % |
| --- | ---: | ---: | ---: | ---: |
| Random Monkey | 15.84 | 14.7 | 1.33 | 11.5% |
| Least-Clicked | 23.98 | 18.7 | 3.50 | 4.8% |
| **Web PPO (`t=0.5`, 0-shot)** | **27.62** | **25.5** | **3.50** | **2.6%** |

- In live `--crash-on-wipe` scan mode, the web-trained policy triggered the real Swift `fatalError()` (`SIGTRAP`, code `-5`) in **7 steps** (4.0s) with full AX repro steps.
- **AppKit quirk fixed:** When an `AXTextField` holds focus, the first `AXPress` on a SwiftUI `AXPopUpButton` resigns first responder and cancels menu opening; checking value change + retrying once fixed `Picker` cycling reliably.

---

## 4. Live Real-App Test: Glean for Mac (`com.dogukaank.glean`)

Ran the same 204 KB web-trained checkpoint via `rattle.scan_macos --pid <PID> --safe --verbose` against `/Applications/Glean.app` (a Designed-for-iPad iOS app running natively on Apple Silicon).

- **Execution:** 46 native actions in **8.03 seconds**, **26 unique UI states** explored across `Home`, `Bookmark Detail`, `Search`, `Capture`, `Unsorted`, and `Settings`.
- **Safe-mode verified:** Zero destructive actions, zero deleted/hidden saves, zero external Safari launches or Apple Pay prompts.
- **Findings surfaced on Glean:**
  1. **iOS-on-Mac dead keyboard button (`s30`):** Filling `Search` (`A title, a phrase, or an idea`) exposed `AXButton 'Dismiss keyboard'` (`glean.keyboard.dismiss`), which produces no UI effect on macOS where no software keyboard is shown.
  2. **`Unsorted` review button (`s22`):** `AXButton 'Mark this save as reviewed'` registered as a no-op within the 110 ms settle window — worth verifying manually on iPad-on-Mac.
  3. **Popover/Menu AX gap (`s13–s20`):** Clicking `AXButton 'More'` on a bookmark detail view blocked subsequent clicks on `Capture`, `Back`, `Settings`, and `Search` until `Unsorted` dismissed the overlay. `rattle-ax` currently checks `AXSheets` but does not yet walk `AXPopover` / floating `AXMenu` overlays.
  4. **App-restart control (`s45–s46`):** Navigating to `Settings` → `Türkçe` → `Şimdi Yeniden Başlat` (Restart Now) cleanly restarted the app mid-episode; added `restart` / `relaunch` / `yeniden başlat` to the `--safe` blocklist.

---

## Next Engineering Priorities

1. **Walk `AXPopover` and floating `AXMenu` windows in `native/rattle-ax/main.swift`** so SwiftUI `.menu` / `.popover` overlays (like Glean's `More` button) are entered and explored instead of blocking background controls.
2. **iOS Simulator adapter via XCUITest (`XCUIApplication`) HTTP bridge** — Homebrew `axe 1.7.1` currently breaks on Xcode 27 because `SimulatorKit.framework` moved to `Contents/SharedFrameworks/`; an official XCUITest runner avoids private-framework fragility and reuses the exact same 28-feature policy contract.
