"""iOS Simulator RL environment backed by official Apple XCUITest HTTP bridge."""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

from feeler.env import FEATURE_DIM, MAX_ELEMENTS, ElementStats, StepInfo, _virtual_wait_elem
from feeler.macos_env import _SAFE_BLOCKLIST_RE

_ROLES = ("button", "link", "text_input", "checkbox", "select", "tab", "other")
_ROLE_TO_IDX = {r: i for i, r in enumerate(_ROLES)}


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def ensure_ios_runner_project(repo_root: Path | None = None) -> Path:
    root = repo_root or _repo_root()
    ios_dir = root / "native" / "feeler-ios"
    proj = ios_dir / "FeelerIOSRunner.xcodeproj"
    yml = ios_dir / "project.yml"
    if not proj.exists() or yml.stat().st_mtime > proj.stat().st_mtime:
        subprocess.run(["xcodegen", "generate", "--spec", str(yml), "--project", str(ios_dir)], check=True)
    return proj


class IOSSimulatorEnv:
    """Drives any installed iOS Simulator app via XCUITest HTTP bridge using feeler's exact 28-dim contract."""

    def __init__(
        self,
        bundle_id: str,
        udid: str,
        port: int = 19876,
        max_steps: int = 45,
        max_elements: int = MAX_ELEMENTS,
        settle_ms: int = 120,
        safe_mode: bool = True,
        relaunch_on_reset: bool = False,
        reduce_motion: bool = True,
        derived_data: Path | None = None,
    ) -> None:
        self.bundle_id = bundle_id
        self.udid = udid
        self.port = port
        self.max_steps = max_steps
        self.max_elements = max_elements
        self.settle_ms = settle_ms
        self.safe_mode = safe_mode
        self.relaunch_on_reset = relaunch_on_reset
        self.reduce_motion = reduce_motion
        self._prev_reduce_motion: str | None = None
        self._base_url = f"http://127.0.0.1:{port}"

        if self.reduce_motion:
            self._enable_reduce_motion()

        self._proj = ensure_ios_runner_project()
        import os

        default_dd = _repo_root() / "native" / "feeler-ios" / ".derived"
        if not os.access(_repo_root() / "native" / "feeler-ios", os.W_OK):
            default_dd = Path.home() / ".cache" / "feeler" / "ios-derived"
        self._dd = derived_data or default_dd

        self._xcode_proc: subprocess.Popen[str] | None = None
        self._start_bridge()

        # Episode state
        self._step_idx = 0
        self._visited_states: dict[str, int] = {}
        self._elem_stats: dict[str, ElementStats] = {}
        self._seen_elem_sigs: set[str] = set()
        self._discovered_failures: set[str] = set()
        self._recent_screens: list[str] = []
        self._last_action_changed = False
        self._current_snapshot: dict[str, Any] = {}
        self._current_elements: list[dict[str, Any]] = []
        self._current_screen_sig: str = ""

    def _enable_reduce_motion(self) -> None:
        try:
            res = subprocess.run(
                ["xcrun", "simctl", "spawn", self.udid, "defaults", "read", "com.apple.Accessibility", "ReduceMotionEnabled"],
                capture_output=True,
                text=True,
                check=False,
            )
            self._prev_reduce_motion = res.stdout.strip() if res.returncode == 0 else "0"
            subprocess.run(
                ["xcrun", "simctl", "spawn", self.udid, "defaults", "write", "com.apple.Accessibility", "ReduceMotionEnabled", "-int", "1"],
                capture_output=True,
                check=False,
            )
        except Exception:
            self._prev_reduce_motion = None

    def _restore_reduce_motion(self) -> None:
        if self._prev_reduce_motion is None:
            return
        try:
            val = "1" if self._prev_reduce_motion in ("1", "true", "YES") else "0"
            subprocess.run(
                ["xcrun", "simctl", "spawn", self.udid, "defaults", "write", "com.apple.Accessibility", "ReduceMotionEnabled", "-int", val],
                capture_output=True,
                check=False,
            )
        except Exception:
            pass
        self._prev_reduce_motion = None

    def _http(self, method: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(f"{self._base_url}{path}", data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _start_bridge(self) -> None:
        # Check if an existing bridge is already listening on this port.
        try:
            h = self._http("GET", "/health", timeout=1.0)
            if h.get("ok") and h.get("bundleId") == self.bundle_id:
                return
        except Exception:
            pass

        env = dict(**subprocess.os.environ)
        env["TEST_RUNNER_FEELER_BUNDLE_ID"] = self.bundle_id
        env["TEST_RUNNER_FEELER_PORT"] = str(self.port)
        env["TEST_RUNNER_FEELER_RELAUNCH"] = "1" if self.relaunch_on_reset else "0"

        # Build once if needed so subsequent runs launch in ~4 seconds via test-without-building.
        xctestrun_files = list((self._dd / "Build" / "Products").glob("*.xctestrun")) if (self._dd / "Build" / "Products").exists() else []
        swift_src = _repo_root() / "native" / "feeler-ios" / "BridgeTests" / "FeelerBridgeTests.swift"
        needs_build = not xctestrun_files or (swift_src.stat().st_mtime > max(f.stat().st_mtime for f in xctestrun_files))
        if needs_build:
            subprocess.run(
                [
                    "xcodebuild",
                    "build-for-testing",
                    "-project",
                    str(self._proj),
                    "-scheme",
                    "FeelerIOSBridge",
                    "-destination",
                    f"platform=iOS Simulator,id={self.udid}",
                    "-derivedDataPath",
                    str(self._dd),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )

        cmd = [
            "xcodebuild",
            "test-without-building",
            "-project",
            str(self._proj),
            "-scheme",
            "FeelerIOSBridge",
            "-destination",
            f"platform=iOS Simulator,id={self.udid}",
            "-derivedDataPath",
            str(self._dd),
            "-only-testing:FeelerIOSBridge/FeelerBridgeTests/testServeBridge",
        ]
        self._xcode_proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        # Wait up to 90s for initial xcodebuild compile + simulator runner boot.
        deadline = time.time() + 90.0
        while time.time() < deadline:
            if self._xcode_proc.poll() is not None:
                out = self._xcode_proc.stdout.read() if self._xcode_proc.stdout else ""
                raise RuntimeError(f"xcodebuild exited early ({self._xcode_proc.returncode}):\n{out[-1500:]}")
            try:
                h = self._http("GET", "/health", timeout=1.0)
                if h.get("ok"):
                    return
            except Exception:
                time.sleep(0.5)
        raise TimeoutError("Timed out waiting for FeelerIOSBridge HTTP server on Simulator")

    def _hash_digest(self, digest: str) -> str:
        return hashlib.sha1(digest.encode("utf-8")).hexdigest()[:16]

    def _encode_snapshot(self, snap: dict[str, Any]) -> tuple[np.ndarray, np.ndarray]:
        self._current_snapshot = snap
        raw_elems = snap.get("elements", [])
        if self.safe_mode:
            elems = [
                e for e in raw_elems
                if not (e.get("role") == "link")
                and not _SAFE_BLOCKLIST_RE.search(f"{e.get('label', '')} {e.get('sig', '')}")
            ]
        else:
            elems = list(raw_elems)
        if snap.get("isLoading", False):
            elems = elems[: self.max_elements - 1] + [_virtual_wait_elem()]
        else:
            elems = elems[: self.max_elements]
        self._current_elements = elems
        self._current_screen_sig = self._hash_digest(snap.get("domDigest", ""))

        if self._visited_states.get(self._current_screen_sig, 0) == 0:
            self._visited_states[self._current_screen_sig] = 1

        curr_sigs = {e["sig"] for e in elems}
        obs = np.zeros((self.max_elements, FEATURE_DIM), dtype=np.float32)
        mask = np.zeros((self.max_elements,), dtype=np.bool_)

        screen_visit_feat = min(math.log1p(self._visited_states.get(self._current_screen_sig, 1)) / 3.0, 1.0)
        in_modal_feat = 1.0 if snap.get("inModal", False) else 0.0
        step_ratio = self._step_idx / max(self.max_steps, 1)
        last_changed_feat = 1.0 if self._last_action_changed else 0.0

        for i, e in enumerate(elems):
            mask[i] = True
            sig = e["sig"]
            st = self._elem_stats.get(sig)
            clicks = st.clicks if st else 0
            never_clicked = 1.0 if clicks == 0 else 0.0
            recency = (1.0 / (1.0 + max(0, self._step_idx - st.last_step))) if (st and clicks > 0) else 0.0
            change_rate = (st.changes / clicks) if (st and clicks > 0) else 0.5
            is_newly_appeared = 1.0 if (self._step_idx > 0 and sig not in self._seen_elem_sigs) else 0.0

            role_idx = _ROLE_TO_IDX.get(e["role"], _ROLE_TO_IDX["other"])
            obs[i, role_idx] = 1.0
            obs[i, 7] = float(e["cx"])
            obs[i, 8] = float(e["cy"])
            obs[i, 9] = float(e["w"])
            obs[i, 10] = float(e["h"])
            obs[i, 11] = 1.0 if e["isPrimary"] else 0.0
            obs[i, 12] = 1.0 if e["isDanger"] else 0.0
            obs[i, 13] = 1.0 if e["isCancel"] else 0.0
            obs[i, 14] = 1.0 if e["isNav"] else 0.0
            obs[i, 15] = 1.0 if e["inModal"] else 0.0
            obs[i, 16] = 1.0 if e["isEmptyInput"] else 0.0
            obs[i, 17] = 1.0 if e["isActive"] else 0.0
            obs[i, 18] = 1.0 if e["hasUnfilledSibling"] else 0.0
            obs[i, 19] = min(math.log1p(clicks) / 3.0, 1.0)
            obs[i, 20] = never_clicked
            obs[i, 21] = recency
            obs[i, 22] = change_rate
            obs[i, 23] = is_newly_appeared
            obs[i, 24] = screen_visit_feat
            obs[i, 25] = in_modal_feat
            obs[i, 26] = step_ratio
            obs[i, 27] = last_changed_feat
            obs[i, 28] = 1.0 if e.get("isWait", False) else 0.0
            obs[i, 29] = 1.0 if e.get("isScroll", False) else 0.0
            obs[i, 30] = 1.0 if snap.get("isLoading", False) else 0.0
            obs[i, 31] = 1.0 if snap.get("canScrollDown", False) else 0.0

        self._seen_elem_sigs.update(curr_sigs)
        return obs, mask

    def reset(self) -> tuple[np.ndarray, np.ndarray]:
        self._step_idx = 0
        self._visited_states.clear()
        self._elem_stats.clear()
        self._seen_elem_sigs.clear()
        self._discovered_failures.clear()
        self._recent_screens.clear()
        self._last_action_changed = False

        self._http("POST", "/activate", {"relaunch": self.relaunch_on_reset})
        time.sleep(0.35)
        snap = self._http("GET", "/snapshot")
        return self._encode_snapshot(snap)

    def current_elements(self) -> list[dict[str, Any]]:
        return self._current_elements

    def step(self, action_idx: int) -> tuple[np.ndarray, np.ndarray, float, bool, StepInfo]:
        assert 0 <= action_idx < len(self._current_elements), f"Invalid action {action_idx}"
        elem = self._current_elements[action_idx]
        sig = elem["sig"]
        prev_raw_digest = self._current_snapshot.get("rawDigest", "")
        was_never_clicked = sig not in self._elem_stats

        if elem.get("isWait", False):
            time.sleep(0.55)
            act_res = {"ok": True, "kind": "wait"}
        else:
            act_res = self._http("POST", "/act", {"idx": elem["idx"]})
            time.sleep(self.settle_ms / 1000.0)
        self._step_idx += 1

        next_snap = self._http("GET", "/snapshot")
        # Retry briefly if a transition or sheet-dismiss animation momentarily exposed zero elements.
        for _ in range(3):
            if next_snap.get("crashed") or next_snap.get("elements"):
                break
            time.sleep(0.25)
            next_snap = self._http("GET", "/snapshot")
        crashed = bool(next_snap.get("crashed", False))

        step_failures: list[str] = []
        step_raw_failures: list[str] = []
        if crashed:
            step_failures.append(f"crash:ios_not_running")
            step_raw_failures.append(f"crash:iOS app {self.bundle_id} crashed / exited (state={next_snap.get('appState')})")

        next_digest = next_snap.get("domDigest", "")
        next_screen_sig = self._hash_digest(next_digest)
        dom_changed = (next_snap.get("rawDigest", "") != prev_raw_digest) or crashed

        is_dead_control = (
            not elem.get("isWait", False)
            and not crashed
            and not next_snap.get("isLoading", False)
            and not dom_changed
            and not step_failures
            and elem["role"] in ("button", "link")
            and not elem["isActive"]
            and not elem["isNav"]
        )
        if is_dead_control:
            step_failures.append(f"dead:{sig}")
            step_raw_failures.append(f"dead:{elem['axRole']} '{elem['label']}' produced no UI effect")

        st = self._elem_stats.setdefault(sig, ElementStats())
        st.clicks += 1
        st.last_step = self._step_idx
        if dom_changed:
            st.changes += 1
        self._last_action_changed = dom_changed

        reward = -0.04
        new_state = (not crashed) and (next_screen_sig not in self._visited_states)
        if not crashed:
            self._visited_states[next_screen_sig] = self._visited_states.get(next_screen_sig, 0) + 1
        if new_state:
            reward += 0.35
        elif was_never_clicked and dom_changed and not crashed:
            reward += 0.15

        new_failures: list[str] = []
        new_raw_failures: list[str] = []
        for idx_f, f in enumerate(step_failures):
            if f not in self._discovered_failures:
                self._discovered_failures.add(f)
                new_failures.append(f)
                new_raw_failures.append(step_raw_failures[idx_f] if idx_f < len(step_raw_failures) else f)
                reward += 2.2 if f.startswith("dead:") else 5.0

        if not dom_changed and not new_failures:
            reward -= 0.20
        elif not new_state and not new_failures and next_screen_sig in self._recent_screens[-3:]:
            reward -= 0.12

        self._recent_screens.append(next_screen_sig)
        if len(self._recent_screens) > 6:
            self._recent_screens.pop(0)

        obs, mask = self._encode_snapshot(next_snap)
        done = crashed or self._step_idx >= self.max_steps or not bool(mask.any())

        kind = act_res.get("kind", "click")
        if kind == "wait":
            action_detail = "wait 550ms (loading)"
        elif kind == "fill":
            action_detail = f"fill {elem['axRole']} '{elem['label']}' = {act_res.get('val')!r}"
        else:
            action_detail = f"tap {elem['axRole']} '{elem['label']}'"

        info = StepInfo(
            screen_sig=next_screen_sig,
            num_elements=len(self._current_elements),
            dom_changed=dom_changed,
            new_state=new_state,
            new_failures=new_failures,
            raw_failures=new_raw_failures,
            total_unique_states=len(self._visited_states),
            total_unique_failures=len(self._discovered_failures),
            seeded_bugs_hit=set(),
            action_label=f"{elem['role']}:{elem['label']}",
            action_detail=action_detail,
            page_url=f"ios://{self.bundle_id}/{next_snap.get('heading') or 'screen'}",
        )
        return obs, mask, float(reward), done, info

    def close(self) -> None:
        try:
            self._http("POST", "/quit", timeout=2.0)
        except Exception:
            pass
        if self._xcode_proc is not None:
            try:
                self._xcode_proc.wait(timeout=4.0)
            except subprocess.TimeoutExpired:
                self._xcode_proc.terminate()
            self._xcode_proc = None
        self._restore_reduce_motion()
