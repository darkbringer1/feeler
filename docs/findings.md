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

## 4. Live Real-App Test: [Glean](https://glean.dogukaan.dev/?ref=rattle) for Mac ([App Store](https://apps.apple.com/app/id6795290477?ct=rattle-findings&mt=8))

Ran the same web-trained checkpoint via `rattle.scan_macos --pid <PID> --safe --verbose` against `/Applications/Glean.app` ([Glean](https://glean.dogukaan.dev/?ref=rattle), `com.dogukaank.glean`, Mac Catalyst on Apple Silicon).

- **Execution:** 46 native actions in **8.03 seconds**, **26 unique UI states** explored across `Home`, `Bookmark Detail`, `Search`, `Capture`, `Unsorted`, and `Settings`.
- **Safe-mode verified:** Zero destructive actions, zero deleted/hidden saves, zero external Safari launches or Apple Pay prompts.
- **Findings surfaced on Glean:**
  1. **iOS-on-Mac dead keyboard button (`s30`):** Filling `Search` (`A title, a phrase, or an idea`) exposed `AXButton 'Dismiss keyboard'` (`glean.keyboard.dismiss`), which produces no UI effect on macOS where no software keyboard is shown.
  2. **`Unsorted` review button (`s22`):** `AXButton 'Mark this save as reviewed'` registered as a no-op within the 110 ms settle window — worth verifying manually on iPad-on-Mac.
  3. **Popover/Menu AX upgrade:** Added `AXPopover` / `AXMenuItem` walking to `native/rattle-ax/main.swift` (skipping `AXMenuBar` and `AXPopUpButton`); clicking `Daha Fazla` (`More`) immediately exposed Glean's SwiftUI menu items (`Sayfayı Glean'de oku`, `Bağlantıyı kopyala`, `Tarayıcıda aç`).
  4. **App-restart & localized safe-mode (`s45–s46`):** Navigating to `Settings` → `Türkçe` → `Şimdi Yeniden Başlat` restarted Glean mid-episode; expanded `--safe` blocklist with English + Turkish destructive/share/restart/browser verbs.

---

## 5. Live Real-App Test: [Glean](https://glean.dogukaan.dev/?ref=rattle) for iOS (`com.dogukaank.glean`, `iPhone 17 Pro` Simulator)

Built an official Apple `XCUITest` (`XCUIApplication` + `Network.framework` `NWListener`) HTTP/JSON bridge (`native/rattle-ios/BridgeTests/RattleBridgeTests.swift`) and Python adapter (`rattle/ios_env.py`, `rattle/scan_ios.py`) sharing the exact same 28-feature vector.

### Real iOS Simulator lessons caught immediately
1. **iOS software keyboard noise:** Without skipping `.keyboard` subtrees, tapping `Dictate` on the iOS keyboard opened Apple's "Siri and Dictation & Privacy" modal full of read-only `UITextView` paragraphs. Filtering `.keyboard` subtrees and excluding read-only `.textView` from editable `text_input` resolved this cleanly.
2. **Fast relaunch via `test-without-building`:** Building `RattleIOSBridge` once with `build-for-testing` lets subsequent runs attach and serve `/snapshot` in ~4 seconds.

### Logged-in iOS Simulator scan (20 taps, zero-shot from web-trained PPO)
- **Coverage:** **16 unique screens in 20 taps (80% novelty rate, 5% waste)** in **35.8 seconds** across `Explore`, `See all`, saved item details, `Settings`, theme/language `XCUIPicker`, `Unsorted`, `More` menu (`Place this save again`), `Capture`, `Home`, and opening + closing the paywall modal (`Explore Standard · $2.99 / month` → `Close`).
- **Cross-platform comparison vs. macOS:**
  - `Mark this save as reviewed` on `Unsorted` **worked cleanly on iOS** (`elems=14 -> 12`, `NEW`), whereas it registered as a no-op on iPad-on-Mac.
  - `Refresh subscription` (`arrow.clockwise`) on `Settings` produced **no visible UI change** within the 180 ms settle window (`dead:P|button|arrow.clockwise`).

### v2 32-feature live re-run on Glean iOS & macOS
- **Glean iOS (`iPhone 17 Pro`, 25 taps in 41.7s):** **17 unique states (4% waste)** across Settings, Dark theme (`Koyu`), `Refresh subscription` (confirmed working this run: `elems 16 -> 12`), `Capture` (typed `https://example.test/rattle` into Turkish `Kaydedilecek bağlantı ya da not`), `Unsorted`, `More` menu (`Copy link`, `Place this save again`, `Read page in Glean`), `Explore`, `Home`, and paywall open/close.
  - Flagged `Capture` → `Paste` producing no UI feedback when clipboard is empty (`dead:P|button|paste`).
  - Surfaced mixed Turkish/English UI state after switching language and tapping `Sonra` ("Later") without restarting.
  - `Read page in Glean` opened an out-of-process reader/browser view (`elems=0` in Glean's XCUITest tree).
- **Glean macOS (9 actions in 1.57s):** Entered `InstaAddict` → `Daha Fazla` → `Bu aygıtta özetle` → `Sayfayı Glean'de oku` → flagged `Kapat` requiring repeated clicks before dismissing. Added a 3×250 ms animation-settle retry to `macos_env.py` and `ios_env.py` so brief transition frames (`elems=0`) don't end episodes early.

### v2 Reduce Motion + animation-settle clean re-run on Glean iOS & macOS
- **Glean iOS (`iPhone 17 Pro`, Reduce Motion enabled, 40 taps in 52.7s, `1.31s/tap`):** **29 unique screens/states (72.5% novelty)** with zero system-chrome noise and zero crashes. Navigated `Explore` → `See all` → item details → `Capture` (`Paste`) → `Settings` (`Dark`, `Sistem`, `Koyu`, `Açık`, `Standard`, `Premium`, `Ücretsiz`, `English`↔`Türkçe`, paywall open & `Close`) → `Unsorted`/`Ayrılmamış` → `More` → `Read page in Glean` → `Close`.
  - Reproduced two no-op findings: `Refresh subscription` (`arrow.clockwise`) and `Bu kaydı incelendi olarak işaretle` (`Unsorted`).
  - Confirmed mixed TR/EN state after switching language without restart (`Unsorted` flipping to `Ayrılmamış` while `Settings`, `More`, `Read page in Glean`, and paywall copy remained English alongside Turkish buttons).
- **Glean macOS (40 actions in 7.05s, `5.7 actions/sec`):** No early animation exits.
  - Reproducibly caught `Kapat` on the `Sayfayı Glean'de oku` reader sheet taking **5 consecutive clicks** (`s05–s09`, 3 `NOP`s) before dismissing.
  - Caught an iPad-on-Mac Accessibility focus trap on `Ara` (`Search`): filling `Bir başlık, bir ifade ya da bir fikir` dropped exposed AX controls from `6 → 1` (leaving only the TextField itself in the AX tree).

---

## 6. v2 Edge-Case Upgrade (Learned `WAIT`, `SCROLL_DOWN`, Infinite Hangs & 5-App Sweep)

Upgraded the shared feature contract to 32 dims (`is_wait_action`, `is_scroll_action`, `screen_is_loading`, `screen_can_scroll`) across Playwright (`[aria-busy]`, `[role="progressbar"]`, in-flight fetches), macOS (`AXProgressIndicator` / `AXBusyIndicator`), and iOS (`.activityIndicator` / `.progressIndicator`). Added 4 real-world edge-case modules to `rattle/gen_app.py` (async loaders + 35% infinite-spinner hangs, DrawDB-style disabled-until-ready tiles, list→detail→`More` menus, below-the-fold scrollable sections) and a 5th unseen held-out app (`apps/async_app.html`, 6 bugs).

- **700-episode procedural v2 training** (50,306 params, 205.7 KB, 11.6 min on CPU) swept all 5 unseen held-out apps (34 total seeded bugs):
  - **Aggregate:** Rattle PPO (`greedy`) hit **5.20 bugs/ep** (vs `Least-Clicked` `4.38`, `Random` `2.28`), **19.6 steps to 3 bugs** (vs `29.1` / `52.4`), and **11.8% waste** (vs `28.2%` / `31.7%`). `t=1.0` uncovered **32 / 34** unique bugs zero-shot.
  - **On `async_app.html` (edge-case stress test):** `Least-Clicked` collapsed to **3.00 bugs/ep, 4/6 union, 76.8% waste**; Rattle PPO hit **6/6 bugs** (`t=1.0`/`t=0.5`) and **5.00 bugs/ep greedy** with **14.0% waste** (**5.5× less waste**, **2.2× faster** to 3 bugs).

---

## Next Engineering Priorities

1. **Optional CoreML / ONNX export** of the 204 KB `CandidateScorerPolicy` so iOS/macOS XCUITest suites can run exploratory sweeps natively in Swift with zero Python runtime.
2. **Continuous regression diffing (`--compare`) for `rattle.scan_macos` and `rattle.scan_ios`** matching the web `rattle.scan --compare` workflow.
