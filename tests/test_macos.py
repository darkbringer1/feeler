"""Live macOS AXUIElement integration tests for feeler's native adapter."""

from __future__ import annotations

import sys

import pytest

from feeler.env import FEATURE_DIM, MAX_ELEMENTS
from feeler.macos_env import MacOSAXEnv, ensure_native_binaries

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS Accessibility tests require darwin")


def _click(env: MacOSAXEnv, substr: str):
    elems = env.current_elements()
    matches = [i for i, e in enumerate(elems) if substr.lower() in e["label"].lower()]
    assert matches, f"No AX element matching {substr!r}; available: {[e['label'] for e in elems]}"
    return env.step(matches[0])


def test_macos_ax_extracts_swiftui_controls_and_catches_dead_button() -> None:
    ax_bin, demo_bin = ensure_native_binaries()
    env = MacOSAXEnv(app_cmd=[str(demo_bin)], max_steps=15, settle_ms=100, ax_binary=ax_bin)
    try:
        obs, mask = env.reset()
        assert obs.shape == (MAX_ELEMENTS, FEATURE_DIM)
        assert int(mask.sum()) >= 5

        _, _, rew, _, info = _click(env, "Export Ledger")
        assert any(f.startswith("dead:") for f in info.new_failures)
        assert "dead_export_btn" in info.seeded_bugs_hit
        assert rew > 1.5
    finally:
        env.close()


def test_macos_ax_fills_textfields_cycles_picker_and_triggers_runtime_error() -> None:
    ax_bin, demo_bin = ensure_native_binaries()
    env = MacOSAXEnv(app_cmd=[str(demo_bin)], max_steps=20, settle_ms=120, ax_binary=ax_bin)
    try:
        env.reset()
        _click(env, "Transfers")
        _click(env, "Recipient name")
        _click(env, "Transfer amount")
        _click(env, "picker-rail")  # ACH -> Domestic Wire
        _click(env, "picker-rail")  # Domestic Wire -> Express Wire
        _, _, rew, _, info = _click(env, "Send Transfer")
        assert any(f.startswith("stderr:") for f in info.new_failures)
        assert "transfer_express_err" in info.seeded_bugs_hit
        assert rew > 4.0
    finally:
        env.close()


def test_macos_ax_detects_real_swift_fatal_error_sigtrap_crash_in_sheet() -> None:
    ax_bin, demo_bin = ensure_native_binaries()
    env = MacOSAXEnv(
        app_cmd=[str(demo_bin), "--crash-on-wipe"],
        max_steps=15,
        settle_ms=150,
        ax_binary=ax_bin,
    )
    try:
        env.reset()
        _click(env, "Settings")
        _click(env, "Reset Vault")

        # Inside SwiftUI .sheet modal: background nav should be hidden.
        labels = [e["label"] for e in env.current_elements()]
        assert any("Confirm permanent wipe" in l for l in labels)
        assert "Overview" not in labels

        _click(env, "Confirm permanent wipe")
        _, _, rew, done, info = _click(env, "Confirm Wipe")
        assert done is True
        assert any(f.startswith("crash:") for f in info.new_failures)
        assert "danger_wipe_crash" in info.seeded_bugs_hit
        assert rew > 4.0
    finally:
        env.close()
