"""Native macOS Accessibility (AXUIElement) RL environment sharing feeler's 28-dim feature contract."""

from __future__ import annotations

import hashlib
import json
import math
import queue
import re
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from feeler.env import FEATURE_DIM, MAX_ELEMENTS, ElementStats, StepInfo, _virtual_wait_elem

_ROLES = ("button", "link", "text_input", "checkbox", "select", "tab", "other")
_ROLE_TO_IDX = {r: i for i, r in enumerate(_ROLES)}

_RUNTIME_ERR_RE = re.compile(
    r"(\[RUNTIME_ERROR\]|Fatal error:|Assertion failed|NSException|Terminating app due to uncaught exception)",
    re.IGNORECASE,
)

# Blocked when safe_mode=True (default for live --pid / --bundle-id scans on real user apps).
_SAFE_BLOCKLIST_RE = re.compile(
    r"(delete|remove|erase|wipe|reset|clear all|trash|archive|hide this|sign out|log out|logout|unsubscribe|"
    r"subscribe|purchase|buy|pay|upgrade|cancel subscription|delete account|uninstall|restore purchases|"
    r"restart|relaunch|quit|open in safari|open link|\bshare\b|export|import|"
    r"continue with apple|sign in with apple|privacy policy|terms of use|terms of service|"
    r"paylaş|sil|kaldır|sıfırla|çıkış|abone|satın|dışa aktar|içe aktar|yeniden başlat|gizle|arşivle|tarayıcıda aç)",
    re.IGNORECASE,
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def ensure_native_binaries(repo_root: Path | None = None) -> tuple[Path, Path]:
    """Compile native/bin/feeler-ax and native/bin/LedgerMac if missing or stale."""
    import os

    root = repo_root or _repo_root()
    bin_dir = root / "native" / "bin"
    if not bin_dir.exists() and not os.access(root / "native", os.W_OK):
        bin_dir = Path.home() / ".cache" / "feeler" / "bin"
    elif bin_dir.exists() and not os.access(bin_dir, os.W_OK):
        ax_pre = bin_dir / "feeler-ax"
        demo_pre = bin_dir / "LedgerMac"
        if ax_pre.exists():
            return ax_pre, demo_pre
        bin_dir = Path.home() / ".cache" / "feeler" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)

    ax_src = root / "native" / "feeler-ax" / "main.swift"
    ax_bin = bin_dir / "feeler-ax"
    if not ax_bin.exists() or ax_src.stat().st_mtime > ax_bin.stat().st_mtime:
        subprocess.run(
            ["swiftc", "-O", str(ax_src), "-framework", "ApplicationServices", "-framework", "AppKit", "-o", str(ax_bin)],
            check=True,
        )

    demo_src = root / "native" / "DemoApp" / "main.swift"
    demo_bin = bin_dir / "LedgerMac"
    if demo_src.exists() and (not demo_bin.exists() or demo_src.stat().st_mtime > demo_bin.stat().st_mtime):
        subprocess.run(
            ["swiftc", "-O", str(demo_src), "-framework", "SwiftUI", "-framework", "AppKit", "-o", str(demo_bin)],
            check=True,
        )

    return ax_bin, demo_bin


class MacOSAXEnv:
    """Drives any macOS app via AXUIElement and emits the exact 28-float vector used by web-trained feeler PPO."""

    def __init__(
        self,
        app_cmd: list[str] | None = None,
        pid: int | None = None,
        max_steps: int = 45,
        max_elements: int = MAX_ELEMENTS,
        settle_ms: int = 90,
        safe_mode: bool = False,
        ax_binary: Path | None = None,
    ) -> None:
        if app_cmd is None and pid is None:
            raise ValueError("Provide either app_cmd or pid")
        self.app_cmd = app_cmd
        self._fixed_pid = pid
        self.max_steps = max_steps
        self.max_elements = max_elements
        self.settle_ms = settle_ms
        self.safe_mode = safe_mode

        if ax_binary is None:
            ax_binary, _ = ensure_native_binaries()
        self._ax_binary = ax_binary
        self._ax_proc = subprocess.Popen(
            [str(self._ax_binary)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )

        self._app_proc: subprocess.Popen[str] | None = None
        self._stderr_queue: queue.Queue[str] = queue.Queue()
        self._stderr_thread: threading.Thread | None = None

        # Episode state
        self._step_idx = 0
        self._visited_states: dict[str, int] = {}
        self._elem_stats: dict[str, ElementStats] = {}
        self._seen_elem_sigs: set[str] = set()
        self._discovered_failures: set[str] = set()
        self._seeded_bugs: set[str] = set()
        self._recent_screens: list[str] = []
        self._last_action_changed = False
        self._current_snapshot: dict[str, Any] = {}
        self._current_elements: list[dict[str, Any]] = []
        self._current_screen_sig: str = ""

    def _active_pid(self) -> int:
        if self._app_proc is not None:
            return self._app_proc.pid
        assert self._fixed_pid is not None
        return self._fixed_pid

    def _rpc(self, payload: dict[str, Any]) -> dict[str, Any]:
        assert self._ax_proc.stdin is not None and self._ax_proc.stdout is not None
        self._ax_proc.stdin.write(json.dumps(payload) + "\n")
        self._ax_proc.stdin.flush()
        line = self._ax_proc.stdout.readline()
        if not line:
            return {"ok": False, "crashed": False, "error": "ax_bridge_closed", "elements": []}
        return json.loads(line)

    def _start_stderr_reader(self, proc: subprocess.Popen[str]) -> None:
        def _reader() -> None:
            assert proc.stderr is not None
            for line in proc.stderr:
                self._stderr_queue.put(line.rstrip("\n"))

        self._stderr_thread = threading.Thread(target=_reader, daemon=True)
        self._stderr_thread.start()

    def _drain_stderr(self) -> tuple[list[str], list[str]]:
        sigs: list[str] = []
        raws: list[str] = []
        while True:
            try:
                line = self._stderr_queue.get_nowait()
            except queue.Empty:
                break
            if line.startswith("[FEELER_BUG]"):
                bug_id = line.replace("[FEELER_BUG]", "", 1).strip()
                if bug_id:
                    self._seeded_bugs.add(bug_id)
                continue
            if _RUNTIME_ERR_RE.search(line):
                clean = line.replace("[RUNTIME_ERROR]", "", 1).strip()
                norm = re.sub(r"-?\d+", "#", clean[:120])
                sigs.append(f"stderr:{norm}")
                raws.append(f"stderr:{clean[:160]}")
        return sigs, raws

    def _stop_app(self) -> None:
        if self._app_proc is not None:
            if self._app_proc.poll() is None:
                self._app_proc.terminate()
                try:
                    self._app_proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    self._app_proc.kill()
                    self._app_proc.wait(timeout=1.0)
            self._app_proc = None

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
        self._seeded_bugs.clear()
        self._recent_screens.clear()
        self._last_action_changed = False

        # Flush stale stderr lines.
        while not self._stderr_queue.empty():
            try:
                self._stderr_queue.get_nowait()
            except queue.Empty:
                break

        if self.app_cmd is not None:
            self._stop_app()
            self._app_proc = subprocess.Popen(
                self.app_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
            self._start_stderr_reader(self._app_proc)

        snap: dict[str, Any] = {"ok": False, "elements": []}
        for _ in range(30):
            snap = self._rpc({"cmd": "snapshot", "pid": self._active_pid()})
            if snap.get("elements"):
                break
            time.sleep(0.1)

        return self._encode_snapshot(snap)

    def current_elements(self) -> list[dict[str, Any]]:
        return self._current_elements

    def element_click_counts(self) -> list[int]:
        return [self._elem_stats.get(e["sig"], ElementStats()).clicks for e in self._current_elements]

    def seeded_bugs_hit(self) -> set[str]:
        return set(self._seeded_bugs)

    def step(self, action_idx: int) -> tuple[np.ndarray, np.ndarray, float, bool, StepInfo]:
        assert 0 <= action_idx < len(self._current_elements), f"Invalid action {action_idx}"
        elem = self._current_elements[action_idx]
        sig = elem["sig"]
        prev_raw_digest = self._current_snapshot.get("rawDigest", "")
        was_never_clicked = sig not in self._elem_stats

        if elem.get("isWait", False):
            time.sleep(0.5)
            act_res = {"ok": True, "kind": "wait"}
        else:
            act_res = self._rpc({"cmd": "act", "idx": elem["idx"]})
            time.sleep(self.settle_ms / 1000.0)
        self._step_idx += 1

        step_failures, step_raw_failures = self._drain_stderr()

        # Check for real native process crash (e.g., Swift fatalError -> SIGTRAP / -5, SIGABRT / -6).
        crashed = False
        if self._app_proc is not None and self._app_proc.poll() is not None:
            rc = self._app_proc.returncode
            crashed = True
            sig_name = signal.Signals(-rc).name if rc < 0 else f"exit_{rc}"
            step_failures.append(f"crash:{sig_name}")
            step_raw_failures.append(f"crash:process terminated with {sig_name} (code {rc})")
            next_snap = {"ok": False, "crashed": True, "inModal": False, "heading": "", "domDigest": "crashed", "rawDigest": "crashed", "elements": []}
        else:
            next_snap = self._rpc({"cmd": "snapshot", "pid": self._active_pid()})
            # Retry briefly if a sheet/dismiss animation left zero elements momentarily.
            for _ in range(3):
                if next_snap.get("crashed") or next_snap.get("elements"):
                    break
                time.sleep(0.25)
                if self._app_proc is not None and self._app_proc.poll() is not None:
                    break
                next_snap = self._rpc({"cmd": "snapshot", "pid": self._active_pid()})
            if next_snap.get("crashed"):
                crashed = True
                step_failures.append("crash:process_exited")
                step_raw_failures.append("crash:target macOS process exited unexpectedly")

        next_digest = next_snap.get("domDigest", "")
        next_screen_sig = self._hash_digest(next_digest)
        dom_changed = (next_snap.get("rawDigest", "") != prev_raw_digest) or crashed

        # Detect dead native control.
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

        # Exact same failure-weighted reward structure as PlaywrightUIEnv.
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
            action_detail = "wait 500ms (loading)"
        elif kind == "fill":
            action_detail = f"fill {elem['axRole']} '{elem['label']}' = {act_res.get('val')!r}"
        elif kind == "select":
            action_detail = f"select {elem['axRole']} '{elem['label']}' -> {act_res.get('val')!r}"
        else:
            action_detail = f"click {elem['axRole']} '{elem['label']}'"

        info = StepInfo(
            screen_sig=next_screen_sig,
            num_elements=len(self._current_elements),
            dom_changed=dom_changed,
            new_state=new_state,
            new_failures=new_failures,
            raw_failures=new_raw_failures,
            total_unique_states=len(self._visited_states),
            total_unique_failures=len(self._discovered_failures),
            seeded_bugs_hit=self.seeded_bugs_hit(),
            action_label=f"{elem['role']}:{elem['label']}",
            action_detail=action_detail,
            page_url=f"macos://{next_snap.get('heading') or 'window'}",
        )
        return obs, mask, float(reward), done, info

    def close(self) -> None:
        self._stop_app()
        try:
            if self._ax_proc.stdin is not None:
                self._ax_proc.stdin.write('{"cmd":"quit"}\n')
                self._ax_proc.stdin.flush()
            self._ax_proc.wait(timeout=1.5)
        except Exception:
            self._ax_proc.kill()
