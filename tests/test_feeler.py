"""Unit and Playwright integration test suite for feeler."""

from __future__ import annotations

import numpy as np
import pytest
import torch

from feeler.env import FEATURE_DIM, MAX_ELEMENTS, PlaywrightUIEnv
from feeler.eval import ALL_BENCHMARK_APPS
from feeler.gen_app import generate_procedural_app
from feeler.policy import CandidateScorerPolicy
from feeler.scan import compare_reports, scan_url
from feeler.server import LocalAppServer
from feeler.train import compute_gae


def _click_by_label(env: PlaywrightUIEnv, substr: str):
    elems = env.current_elements()
    matches = [i for i, e in enumerate(elems) if substr.lower() in e["label"].lower()]
    assert matches, f"No element matching {substr!r}; available: {[e['label'] for e in elems]}"
    return env.step(matches[0])


# --- Pure unit tests (policy, GAE, generator) ---


def test_policy_respects_mask_strictly() -> None:
    torch.manual_seed(0)
    policy = CandidateScorerPolicy(feature_dim=FEATURE_DIM)
    obs = torch.randn(4, MAX_ELEMENTS, FEATURE_DIM)
    mask = torch.zeros(4, MAX_ELEMENTS, dtype=torch.bool)
    mask[0, :3] = True
    mask[1, :7] = True
    mask[2, :1] = True
    mask[3, :12] = True

    logits, values = policy(obs, mask)
    assert logits.shape == (4, MAX_ELEMENTS)
    assert values.shape == (4,)

    probs = torch.softmax(logits, dim=-1)
    assert torch.allclose(probs[~mask], torch.zeros_like(probs[~mask]), atol=1e-7)
    assert torch.allclose(probs.sum(dim=-1), torch.ones(4), atol=1e-5)

    for b in range(4):
        act_det, _, _ = policy.act(obs[b], mask[b], deterministic=True)
        assert mask[b, act_det].item()
        act_st, _, _ = policy.act(obs[b], mask[b], deterministic=False, temperature=0.5)
        assert mask[b, act_st].item()


def test_gae_respects_episode_boundaries() -> None:
    rewards = np.array([1.0, 2.0, 10.0], dtype=np.float32)
    values = np.array([0.5, 0.5, 0.5], dtype=np.float32)
    dones = np.array([False, True, True], dtype=np.bool_)

    adv, ret = compute_gae(rewards, values, dones, gamma=0.9, lam=0.95)
    # Step 1 is terminal, so step 2's +10 reward must NOT leak backward into step 1 or 0.
    assert np.isclose(adv[1], 2.0 - 0.5, atol=1e-5)
    assert np.isclose(adv[2], 10.0 - 0.5, atol=1e-5)
    assert ret[0] < 4.0


def test_procedural_generator_determinism_and_diversity() -> None:
    html_a, bugs_a = generate_procedural_app(7)
    html_b, bugs_b = generate_procedural_app(7)
    assert html_a == html_b
    assert bugs_a == bugs_b

    layouts = set()
    bug_counts = []
    for seed in range(25):
        html, bugs = generate_procedural_app(seed)
        assert "<!DOCTYPE html>" in html
        assert len(bugs) >= 3
        assert len(bugs) == len(set(bugs))
        layouts.add("sidebar" if '"navLayout": "sidebar"' in html else "topbar")
        bug_counts.append(len(bugs))

    assert layouts == {"sidebar", "topbar"}
    assert min(bug_counts) >= 3


# --- Playwright integration tests ---


def test_counter_spam_does_not_pay_novel_state_reward() -> None:
    env = PlaywrightUIEnv("shop", max_steps=15)
    try:
        env.reset()
        _click_by_label(env, "Catalog")
        _, _, rew1, _, info1 = _click_by_label(env, "Add to Cart")
        _, _, rew2, _, info2 = _click_by_label(env, "Add to Cart")
        _, _, rew3, _, info3 = _click_by_label(env, "Add to Cart")

        assert info1.new_state is True and rew1 > 0.2
        assert info2.new_state is False and rew2 < 0.0
        assert info3.new_state is False and rew3 < 0.0
        assert not info2.new_failures  # not falsely flagged as a dead control
    finally:
        env.close()


def test_modal_focus_trapping_and_checkbox_interaction() -> None:
    env = PlaywrightUIEnv("shop", max_steps=15)
    try:
        env.reset()
        _click_by_label(env, "Settings")
        _click_by_label(env, "Danger Zone")
        _click_by_label(env, "Delete Workspace")

        labels = [e["label"] for e in env.current_elements()]
        assert any("Confirm archive" in l for l in labels)
        assert not any(l == "Dashboard" for l in labels), "Background nav leaked into modal"

        _, _, _, _, info_chk = _click_by_label(env, "Confirm archive")
        assert info_chk.dom_changed is True

        # Cancel becomes a dead control once archive checkbox is checked.
        _, _, _, _, info_cancel = _click_by_label(env, "Cancel")
        assert any(f.startswith("dead:") for f in info_cancel.new_failures)
        assert "settings_modal_trap" in info_cancel.seeded_bugs_hit
    finally:
        env.close()


def test_toggle_button_keeps_stable_signature_when_label_flips() -> None:
    env = PlaywrightUIEnv("banking", max_steps=15)
    try:
        env.reset()
        elems_before = env.current_elements()
        tog_before = next(e for e in elems_before if "freeze" in e["label"].lower())
        assert "Freeze Account" in tog_before["label"]

        _click_by_label(env, "Freeze Account")
        elems_after = env.current_elements()
        tog_after = next(e for e in elems_after if "freeze" in e["label"].lower())
        assert "Unfreeze Account" in tog_after["label"]
        assert tog_before["sig"] == tog_after["sig"], "Flipping toggle label broke element signature stability"
    finally:
        env.close()


def test_crm_multi_step_wizard_and_bulk_delete_500() -> None:
    env = PlaywrightUIEnv("crm", max_steps=20)
    try:
        env.reset()
        # Bulk delete 500
        _click_by_label(env, "Ada Lovelace")
        _, _, rew_del, _, info_del = _click_by_label(env, "Delete Selected")
        assert any(f.startswith("http500:") for f in info_del.new_failures)
        assert "bulk_delete_500" in info_del.seeded_bugs_hit
        assert rew_del > 2.5

        # 5-step Deal Wizard -> Step 3 Enterprise crash
        _click_by_label(env, "Deals")
        _click_by_label(env, "+ New Deal")
        _click_by_label(env, "Deal name")
        _click_by_label(env, "Next Step")
        _click_by_label(env, "Deal tier")  # switches Discovery -> Enterprise
        _click_by_label(env, "Review Deal")
        _, _, rew_wiz, _, info_wiz = _click_by_label(env, "Create Deal")
        assert any(f.startswith("pageerror:") for f in info_wiz.new_failures)
        assert "wizard_step3_crash" in info_wiz.seeded_bugs_hit
        assert rew_wiz > 2.5
    finally:
        env.close()


def test_banking_six_step_intl_wire_crash() -> None:
    env = PlaywrightUIEnv("banking", max_steps=20)
    try:
        env.reset()
        _click_by_label(env, "Transfers")
        _click_by_label(env, "Recipient name")
        _click_by_label(env, "Transfer amount")
        _click_by_label(env, "Transfer rail")  # ACH -> Domestic Wire
        _click_by_label(env, "Transfer rail")  # Domestic Wire -> International Wire
        _click_by_label(env, "Review Transfer")
        _, _, rew, _, info = _click_by_label(env, "Authorize Transfer")
        assert any(f.startswith("pageerror:") for f in info.new_failures)
        assert "intl_wire_crash" in info.seeded_bugs_hit
        assert rew > 2.5
    finally:
        env.close()


@pytest.mark.parametrize("app_name", ALL_BENCHMARK_APPS)
def test_all_benchmark_apps_boot_cleanly(app_name: str) -> None:
    env = PlaywrightUIEnv(app_name, max_steps=5)
    try:
        obs, mask = env.reset()
        assert obs.shape == (MAX_ELEMENTS, FEATURE_DIM)
        assert int(mask.sum()) >= 3
        assert len(env.seeded_bugs_hit()) == 0
    finally:
        env.close()


def test_procedural_apps_load_cleanly_across_episodes() -> None:
    env = PlaywrightUIEnv("procedural", max_steps=10, seed=500)
    try:
        for _ in range(5):
            obs, mask = env.reset()
            assert int(mask.sum()) >= 3
            _, _, _, _, info = env.step(0)
            assert info.num_elements >= 2
    finally:
        env.close()


def test_scan_url_and_compare_reports_diff(tmp_path) -> None:
    # Serve two versions of a tiny HTML app: v1 has an uncaught click crash, v2 fixes it.
    v1_html = """<!DOCTYPE html><html><body>
      <a href="https://external.example.com/nope">External Link</a>
      <button id="btn-run">Run Action</button>
      <script>
        document.getElementById('btn-run').onclick = () => { const x = null; return x.boom(); };
      </script>
    </body></html>"""
    v2_html = """<!DOCTYPE html><html><body>
      <a href="https://external.example.com/nope">External Link</a>
      <button id="btn-run">Run Action</button>
      <div id="out"></div>
      <script>
        document.getElementById('btn-run').onclick = () => { document.getElementById('out').textContent = 'ok'; };
      </script>
    </body></html>"""
    (tmp_path / "v1.html").write_text(v1_html, encoding="utf-8")
    (tmp_path / "v2.html").write_text(v2_html, encoding="utf-8")

    server = LocalAppServer(tmp_path)
    server.start()
    try:
        rep_v1 = scan_url(
            url=server.url_for("v1"),
            checkpoint=None,
            episodes=1,
            steps=5,
            settle_ms=10,
            label="v1",
        )
        rep_v2 = scan_url(
            url=server.url_for("v2"),
            checkpoint=None,
            episodes=1,
            steps=5,
            settle_ms=10,
            label="v2",
        )
    finally:
        server.stop()

    assert rep_v1["findings_count"] == 1
    assert rep_v1["findings"][0]["kind"] == "pageerror"
    assert len(rep_v1["findings"][0]["repro_steps"]) >= 1
    assert rep_v2["findings_count"] == 0

    diff = compare_reports(rep_v1, rep_v2)
    assert len(diff["fixed"]) == 1
    assert len(diff["regressions"]) == 0
    assert len(diff["persisting"]) == 0


def test_async_loading_wait_and_infinite_spinner_hang() -> None:
    env = PlaywrightUIEnv("async_app", max_steps=15, wait_step_ms=180)
    try:
        env.reset()
        # 1. Delayed async load: clicking Generate Audit starts a 140ms spinner -> WAIT reveals Inspect Anomalies -> crash!
        _, _, _, _, info_start = _click_by_label(env, "Generate Audit")
        assert not info_start.new_failures  # must NOT falsely flag as dead while loading!
        assert any(e["label"] == "WAIT" for e in env.current_elements())

        _, _, rew_wait, _, info_wait = _click_by_label(env, "WAIT")
        assert info_wait.dom_changed is True
        assert rew_wait > 0.5  # positive credit for waiting out a spinner
        assert any("Inspect Anomalies" in e["label"] for e in env.current_elements())

        _, _, rew_crash, _, info_crash = _click_by_label(env, "Inspect Anomalies")
        assert any(f.startswith("pageerror:") for f in info_crash.new_failures)
        assert "async_report_crash" in info_crash.seeded_bugs_hit
        assert rew_crash > 4.0

        # 2. Infinite spinner hang: waiting twice while spinner never clears triggers hang: failure!
        _click_by_label(env, "Sync Legacy Cluster")
        _click_by_label(env, "WAIT")
        _, _, rew_hang, _, info_hang = _click_by_label(env, "WAIT")
        assert any(f.startswith("hang:") for f in info_hang.new_failures)
        assert "infinite_spinner_hang" in info_hang.seeded_bugs_hit
        assert rew_hang > 4.0
    finally:
        env.close()


def test_scroll_below_fold_and_disabled_gate_unlock() -> None:
    env = PlaywrightUIEnv("async_app", max_steps=20)
    try:
        env.reset()
        # Disabled gate: Provision Node is disabled until a clickable tile is selected.
        _click_by_label(env, "Provision")
        assert not any("Provision Node" in e["label"] for e in env.current_elements())
        _click_by_label(env, "US-East Primary")
        assert any("Provision Node" in e["label"] for e in env.current_elements())
        _, _, _, _, info_500 = _click_by_label(env, "Provision Node")
        assert any(f.startswith("http500:") for f in info_500.new_failures)
        assert "disabled_gate_500" in info_500.seeded_bugs_hit

        # Below-the-fold scroll: Export Raw Snapshot is hidden until SCROLL_DOWN is chosen.
        _click_by_label(env, "Metrics")
        assert not any("Export Raw Snapshot" in e["label"] for e in env.current_elements())
        assert any(e["label"] == "SCROLL_DOWN" for e in env.current_elements())
        _click_by_label(env, "SCROLL_DOWN")
        assert any("Export Raw Snapshot" in e["label"] for e in env.current_elements())
        _, _, _, _, info_scroll = _click_by_label(env, "Export Raw Snapshot")
        assert any(f.startswith("pageerror:") for f in info_scroll.new_failures)
        assert "below_fold_crash" in info_scroll.seeded_bugs_hit
    finally:
        env.close()


def test_cli_doctor_json_reports_bundled_weights(tmp_path: Path) -> None:
    import json
    import subprocess
    import sys

    res = subprocess.run(
        [sys.executable, "-m", "feeler", "doctor", "--json"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["checkpoint"]["found"] is True
    assert payload["checkpoint"]["path"].endswith("feeler_v2.pt")
    assert payload["web"]["ready"] is True


def test_cli_web_json_and_fail_on_findings_from_external_cwd(tmp_path: Path) -> None:
    import json
    import subprocess
    import sys

    v1_html = """<!DOCTYPE html><html><body>
      <button id="btn-boom">Boom</button>
      <script>
        document.getElementById('btn-boom').onclick = () => { throw new Error('cli boom'); };
      </script>
    </body></html>"""
    v2_html = """<!DOCTYPE html><html><body>
      <button id="btn-ok">OK</button>
      <div id="out"></div>
      <script>
        document.getElementById('btn-ok').onclick = () => { document.getElementById('out').textContent = 'done'; };
      </script>
    </body></html>"""
    app_dir = tmp_path / "site"
    app_dir.mkdir()
    (app_dir / "v1.html").write_text(v1_html, encoding="utf-8")
    (app_dir / "v2.html").write_text(v2_html, encoding="utf-8")

    out_v1 = tmp_path / "v1.json"
    out_v2 = tmp_path / "v2.json"

    server = LocalAppServer(app_dir)
    server.start()
    try:
        r1 = subprocess.run(
            [
                sys.executable, "-m", "feeler", "web", server.url_for("v1"),
                "--episodes", "1", "--steps", "5", "--settle-ms", "10",
                "--out", str(out_v1), "--json", "--fail-on-findings",
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        r2 = subprocess.run(
            [
                sys.executable, "-m", "feeler", "web", server.url_for("v2"),
                "--episodes", "1", "--steps", "5", "--settle-ms", "10",
                "--out", str(out_v2), "--json", "--fail-on-findings",
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        server.stop()

    assert r1.returncode == 1
    rep1 = json.loads(r1.stdout)
    assert rep1["findings_count"] == 1
    assert rep1["checkpoint"].endswith("feeler_v2.pt")

    assert r2.returncode == 0
    rep2 = json.loads(r2.stdout)
    assert rep2["findings_count"] == 0

    # Compare v1 -> v2 (fixed, no regressions -> exit 0)
    cmp_ok = subprocess.run(
        [sys.executable, "-m", "feeler", "compare", str(out_v1), str(out_v2), "--json", "--fail-on-regressions"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cmp_ok.returncode == 0
    diff_ok = json.loads(cmp_ok.stdout)
    assert len(diff_ok["fixed"]) == 1
    assert len(diff_ok["regressions"]) == 0

    # Compare v2 -> v1 (regression introduced -> exit 1)
    cmp_reg = subprocess.run(
        [sys.executable, "-m", "feeler", "compare", str(out_v2), str(out_v1), "--json", "--fail-on-regressions"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert cmp_reg.returncode == 1
    diff_reg = json.loads(cmp_reg.stdout)
    assert len(diff_reg["regressions"]) == 1


def test_cli_compare_missing_file_returns_exit_2(tmp_path: Path) -> None:
    import json
    import subprocess
    import sys

    res = subprocess.run(
        [sys.executable, "-m", "feeler", "compare", str(tmp_path / "a.json"), str(tmp_path / "b.json"), "--json"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 2
    assert "error" in json.loads(res.stdout)
