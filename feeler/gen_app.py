"""Procedural domain-randomized SPA generator for zero-shot UI exploration training."""

from __future__ import annotations

import json
import random

_VIEW_NAMES = [
    "Overview",
    "Catalog",
    "Queues",
    "Pipelines",
    "Members",
    "Billing",
    "Settings",
    "Reports",
    "Integrations",
    "Alerts",
    "Releases",
    "Archive",
    "Webhooks",
    "Templates",
    "Workspace",
]

_TAB_NAMES = [
    "General",
    "Advanced",
    "Security",
    "Permissions",
    "Limits",
    "Schedules",
    "Tokens",
    "Danger Zone",
    "History",
    "Usage",
]

_ACTION_VERBS = [
    "Save",
    "Apply",
    "Submit",
    "Verify",
    "Sync",
    "Run",
    "Export",
    "Dispatch",
    "Publish",
    "Confirm",
]

_INPUT_PLACEHOLDERS = [
    ("Workspace label", "text"),
    ("Webhook URL", "url"),
    ("Promo code", "text"),
    ("Filter query", "text"),
    ("Destination address", "text"),
    ("Release tag", "text"),
    ("Issue summary", "text"),
    ("Member email", "email"),
    ("Transfer amount", "number"),
]

_SELECT_SETS = [
    ["All", "Active", "Archived"],
    ["Standard", "Priority", "Express"],
    ["Default", "Newest", "Price Low-High"],
    ["Normal", "High", "Urgent"],
    ["Anyone", "Team", "Unassigned"],
]


def generate_procedural_app(seed: int) -> tuple[str, list[str]]:
    """Return (html_source, seeded_bug_ids) for a randomized multi-view SPA."""
    rng = random.Random(seed)

    nav_layout = rng.choice(["topbar", "sidebar", "topbar", "sidebar"])
    num_views = rng.randint(3, 5)
    views = rng.sample(_VIEW_NAMES, num_views)
    bug_ids: list[str] = []

    spec_views: list[dict] = []
    # Distribute diverse UI modules across views so every episode trains on real-world edge cases too.
    module_pool = [
        "form",
        "combo",
        "drilldown",
        "modal_form",
        "modal_trap",
        "dead_and_counter",
        "wizard",
        "bulk_list",
        "toggle_distractor",
        "benign_form",
        "async_loader",
        "disabled_gate",
        "detail_menu",
        "scrollable_section",
    ]
    rng.shuffle(module_pool)

    # Always include at least one async_loader or disabled_gate or scrollable_section per episode so PPO sees edge cases often.
    edge_pick = rng.choice(["async_loader", "disabled_gate", "detail_menu", "scrollable_section"])
    chosen_mods = [edge_pick] + [m for m in module_pool if m != edge_pick][: min(len(module_pool) - 1, num_views + rng.randint(2, 4))]
    rng.shuffle(chosen_mods)

    view_modules: list[list[str]] = [[] for _ in range(num_views)]
    for i, mod in enumerate(chosen_mods):
        view_modules[i % num_views].append(mod)

    for vi, vname in enumerate(views):
        mods_cfg: list[dict] = []
        for mi, mtype in enumerate(view_modules[vi]):
            mid = f"v{vi}_m{mi}"
            if mtype == "form":
                ph1, t1 = rng.choice(_INPUT_PLACEHOLDERS)
                needs_check = rng.random() < 0.4
                err_kind = rng.choice(["http500", "console"])
                bug_id = f"bug_form_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "form",
                        "title": f"{vname} Config",
                        "placeholder": ph1,
                        "inputType": t1,
                        "prefill": "Default" if rng.random() < 0.35 else "",
                        "needsCheck": needs_check,
                        "submitLabel": f"{rng.choice(_ACTION_VERBS)} {vname}",
                        "bugId": bug_id,
                        "errKind": err_kind,
                    }
                )
            elif mtype == "benign_form":
                ph1, t1 = rng.choice(_INPUT_PLACEHOLDERS)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "form",
                        "title": f"Quick {vname} Note",
                        "placeholder": ph1,
                        "inputType": t1,
                        "prefill": "",
                        "needsCheck": False,
                        "submitLabel": f"Update {vname}",
                        "bugId": None,
                        "errKind": None,
                    }
                )
            elif mtype == "combo":
                opts_a = rng.choice(_SELECT_SETS)
                use_checkbox = rng.random() < 0.5
                opts_b = rng.choice([s for s in _SELECT_SETS if s != opts_a])
                target_a = rng.randint(1, len(opts_a) - 1)
                target_b = 1 if use_checkbox else rng.randint(1, len(opts_b) - 1)
                bug_id = f"bug_combo_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "combo",
                        "title": f"{vname} Filters",
                        "optsA": opts_a,
                        "useCheckbox": use_checkbox,
                        "optsB": opts_b,
                        "targetA": target_a,
                        "targetB": target_b,
                        "bugId": bug_id,
                    }
                )
            elif mtype == "drilldown":
                tabs = rng.sample(_TAB_NAMES, 3)
                bug_tab = rng.randint(1, 2)
                bug_id = f"bug_deep_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "drilldown",
                        "title": f"{vname} Controls",
                        "tabs": tabs,
                        "bugTab": bug_tab,
                        "step1Label": f"Prepare {tabs[bug_tab]}",
                        "step2Label": f"Confirm {tabs[bug_tab]}",
                        "bugId": bug_id,
                    }
                )
            elif mtype == "modal_form":
                ph, itype = rng.choice(_INPUT_PLACEHOLDERS)
                opts = rng.choice(_SELECT_SETS)
                target_opt = rng.randint(1, len(opts) - 1)
                bug_id = f"bug_modal_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "modal_form",
                        "title": f"New {vname} Entry",
                        "triggerLabel": f"+ New {vname}",
                        "placeholder": ph,
                        "inputType": itype,
                        "opts": opts,
                        "targetOpt": target_opt,
                        "submitLabel": f"Create {vname}",
                        "bugId": bug_id,
                    }
                )
            elif mtype == "modal_trap":
                bug_id = f"bug_trap_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "modal_trap",
                        "title": f"Purge {vname}",
                        "triggerLabel": f"Delete {vname}",
                        "bugId": bug_id,
                    }
                )
            elif mtype == "dead_and_counter":
                bug_id = f"bug_dead_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "dead_and_counter",
                        "title": f"{vname} Utilities",
                        "deadLabel": f"Export {vname} CSV",
                        "counterLabel": f"Add {vname} Item",
                        "bugId": bug_id,
                    }
                )
            elif mtype == "wizard":
                ph, itype = rng.choice(_INPUT_PLACEHOLDERS)
                opts = rng.choice(_SELECT_SETS)
                target_opt = rng.randint(1, len(opts) - 1)
                bug_id = f"bug_wiz_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "wizard",
                        "title": f"{vname} Setup Wizard",
                        "triggerLabel": f"+ Start {vname} Flow",
                        "placeholder": ph,
                        "inputType": itype,
                        "opts": opts,
                        "targetOpt": target_opt,
                        "bugId": bug_id,
                    }
                )
            elif mtype == "bulk_list":
                bug_id = f"bug_bulk_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "bulk_list",
                        "title": f"{vname} Records",
                        "actionLabel": f"Remove Selected {vname}",
                        "bugId": bug_id,
                    }
                )
            elif mtype == "toggle_distractor":
                buggy = rng.random() < 0.4
                bug_id = f"bug_tog_{mid}" if buggy else None
                if bug_id:
                    bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "toggle_distractor",
                        "title": f"{vname} Lock",
                        "bugId": bug_id,
                    }
                )
            elif mtype == "async_loader":
                is_hang = rng.random() < 0.35
                bug_id = f"bug_hang_{mid}" if is_hang else f"bug_async_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "async_loader",
                        "title": f"{vname} Async Sync",
                        "triggerLabel": f"Load {vname} Report",
                        "revealLabel": f"Inspect {vname} Result",
                        "isHang": is_hang,
                        "delayMs": rng.choice([120, 150]),
                        "bugId": bug_id,
                    }
                )
            elif mtype == "disabled_gate":
                bug_id = f"bug_gate_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "disabled_gate",
                        "title": f"{vname} Selector",
                        "optionA": f"{vname} Alpha",
                        "optionB": f"{vname} Beta",
                        "submitLabel": f"Confirm {vname}",
                        "bugId": bug_id,
                    }
                )
            elif mtype == "detail_menu":
                bug_id = f"bug_menu_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "detail_menu",
                        "title": f"{vname} Items",
                        "itemLabel": f"Open {vname} #1",
                        "actionLabel": f"Escalate {vname}",
                        "bugId": bug_id,
                    }
                )
            elif mtype == "scrollable_section":
                bug_id = f"bug_scroll_{mid}"
                bug_ids.append(bug_id)
                mods_cfg.append(
                    {
                        "id": mid,
                        "type": "scrollable_section",
                        "title": f"{vname} Deep Footer",
                        "actionLabel": f"Run Deep {vname}",
                        "bugId": bug_id,
                    }
                )
        spec_views.append({"id": f"view_{vi}", "name": vname, "modules": mods_cfg})

    spec_json = json.dumps({"navLayout": nav_layout, "views": spec_views})

    layout_css = (
        "body { display: flex; min-height: 100vh; }"
        "nav { width: 190px; background: #111827; color: #f8fafc; padding: 14px; display: flex; flex-direction: column; gap: 8px; }"
        "main { flex: 1; padding: 18px; }"
        if nav_layout == "sidebar"
        else "nav { display: flex; gap: 10px; align-items: center; padding: 12px 18px; background: #111827; color: #f8fafc; }"
        "main { max-width: 920px; margin: 18px auto; padding: 0 18px; }"
    )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Procedural App {seed}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif; margin: 0; background: #f8fafc; color: #0f172a; }}
    {layout_css}
    nav button {{ background: #1f2937; color: #f8fafc; border: 1px solid #374151; padding: 8px 12px; border-radius: 6px; cursor: pointer; text-align: left; }}
    nav button.active {{ background: #2563eb; border-color: #2563eb; }}
    .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; margin-bottom: 14px; }}
    .row {{ display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin: 8px 0; }}
    button {{ padding: 7px 12px; border-radius: 6px; border: 1px solid #cbd5e1; background: #fff; cursor: pointer; }}
    button.primary {{ background: #2563eb; color: #fff; border-color: #2563eb; }}
    button.danger {{ background: #dc2626; color: #fff; border-color: #dc2626; }}
    input, select {{ padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 6px; }}
    .msg {{ padding: 6px 10px; background: #f1f5f9; border-radius: 6px; font-size: 13px; margin-top: 6px; }}
    .modal-bg {{ position: fixed; inset: 0; background: rgba(15,23,42,0.45); display: flex; align-items: center; justify-content: center; }}
    .modal {{ background: #fff; padding: 18px; border-radius: 10px; width: 380px; }}
    .spinner {{ display: inline-block; padding: 6px 10px; background: #fef3c7; border: 1px solid #f59e0b; border-radius: 6px; font-size: 13px; }}
    .tile {{ padding: 10px 14px; border: 2px solid #cbd5e1; border-radius: 8px; cursor: pointer; background: #f8fafc; }}
    .tile.selected {{ border-color: #2563eb; background: #eff6ff; }}
    .menu {{ border: 1px solid #cbd5e1; border-radius: 8px; padding: 8px; display: inline-flex; flex-direction: column; gap: 6px; margin-top: 6px; }}
    .spacer {{ height: 240px; background: #f1f5f9; border: 1px dashed #cbd5e1; border-radius: 8px; margin: 10px 0; padding: 12px; }}
    button:disabled {{ opacity: 0.45; cursor: not-allowed; }}
  </style>
</head>
<body>
  <nav id="nav"></nav>
  <main id="app"></main>
  <div id="overlay"></div>
  <script>
    window.__feeler_bugs = new Set();
    function markBug(id) {{ if (id) window.__feeler_bugs.add(id); }}

    const SPEC = {spec_json};
    const state = {{
      route: SPEC.views[0].id,
      vals: {{}},
      checks: {{}},
      selects: {{}},
      tabs: {{}},
      steps: {{}},
      msgs: {{}},
      counts: {{}},
      modal: null,
    }};

    for (const v of SPEC.views) {{
      for (const m of v.modules) {{
        if (m.type === 'form') state.vals[m.id] = m.prefill || '';
        if (m.type === 'drilldown') {{ state.tabs[m.id] = 0; state.steps[m.id] = 0; }}
        if (m.type === 'dead_and_counter') state.counts[m.id] = 0;
        if (m.type === 'combo') {{ state.selects[m.id + '_a'] = 0; state.selects[m.id + '_b'] = 0; state.checks[m.id + '_b'] = false; }}
        if (m.type === 'modal_form') {{ state.vals[m.id] = ''; state.selects[m.id] = 0; }}
        if (m.type === 'modal_trap') {{ state.checks[m.id] = false; }}
        if (m.type === 'wizard') {{ state.steps[m.id] = 1; state.vals[m.id] = ''; state.selects[m.id] = 0; }}
        if (m.type === 'bulk_list') {{ state.checks[m.id + '_0'] = false; state.checks[m.id + '_1'] = false; }}
        if (m.type === 'toggle_distractor') {{ state.checks[m.id] = false; }}
        if (m.type === 'async_loader') {{ state.steps[m.id] = 'idle'; }}
        if (m.type === 'disabled_gate') {{ state.vals[m.id] = ''; }}
        if (m.type === 'detail_menu') {{ state.steps[m.id] = 0; state.checks[m.id + '_menu'] = false; }}
      }}
    }}

    function render() {{
      const nav = document.getElementById('nav');
      nav.innerHTML = '<strong>App</strong>' + SPEC.views.map(v => {{
        const badge = v.modules.some(m => m.type === 'dead_and_counter')
          ? ' (' + Object.values(state.counts).reduce((a, b) => a + b, 0) + ')' : '';
        return `<button data-route="${{v.id}}" class="${{state.route === v.id ? 'active' : ''}}">${{v.name}}${{badge}}</button>`;
      }}).join('');
      nav.querySelectorAll('button[data-route]').forEach(b => {{
        b.onclick = () => {{ state.route = b.dataset.route; window.scrollTo(0, 0); render(); }};
      }});

      const view = SPEC.views.find(v => v.id === state.route);
      const app = document.getElementById('app');
      app.innerHTML = `<h2>${{view.name}}</h2>` + view.modules.map(m => renderModule(m)).join('');
      bindModules(view);
      renderModal();
    }}

    function renderModule(m) {{
      const msg = state.msgs[m.id] ? `<div class="msg">${{state.msgs[m.id]}}</div>` : '';
      if (m.type === 'form') {{
        const chk = m.needsCheck ? `<label><input id="chk_${{m.id}}" type="checkbox" ${{state.checks[m.id] ? 'checked' : ''}} /> Confirm option</label>` : '';
        return `<div class="card"><h3>${{m.title}}</h3><div class="row">
          <input id="in_${{m.id}}" type="${{m.inputType}}" placeholder="${{m.placeholder}}" value="${{state.vals[m.id] || ''}}" />
          ${{chk}}
          <button id="btn_${{m.id}}" class="primary">${{m.submitLabel}}</button>
        </div>${{msg}}</div>`;
      }}
      if (m.type === 'combo') {{
        const selA = `<select id="sela_${{m.id}}">${{m.optsA.map((o, i) => `<option value="${{i}}" ${{state.selects[m.id + '_a'] === i ? 'selected' : ''}}>${{o}}</option>`).join('')}}</select>`;
        const partB = m.useCheckbox
          ? `<label><input id="chkb_${{m.id}}" type="checkbox" ${{state.checks[m.id + '_b'] ? 'checked' : ''}} /> Strict mode</label>`
          : `<select id="selb_${{m.id}}">${{m.optsB.map((o, i) => `<option value="${{i}}" ${{state.selects[m.id + '_b'] === i ? 'selected' : ''}}>${{o}}</option>`).join('')}}</select>`;
        return `<div class="card"><h3>${{m.title}}</h3><div class="row">${{selA}} ${{partB}}</div>${{msg}}</div>`;
      }}
      if (m.type === 'drilldown') {{
        const cur = state.tabs[m.id];
        const tabBtns = m.tabs.map((t, i) => `<button role="tab" data-mid="${{m.id}}" data-ti="${{i}}" class="${{cur === i ? 'primary' : ''}}">${{t}}</button>`).join('');
        let body = `<p>Viewing ${{m.tabs[cur]}} configuration.</p>`;
        if (cur === m.bugTab) {{
          body = state.steps[m.id] === 0
            ? `<button id="step1_${{m.id}}" class="primary">${{m.step1Label}}</button>`
            : `<div class="row"><button id="step2_${{m.id}}" class="danger">${{m.step2Label}}</button><button id="back_${{m.id}}">Back</button></div>`;
        }}
        return `<div class="card"><h3>${{m.title}}</h3><div class="row" role="tablist">${{tabBtns}}</div>${{body}}</div>`;
      }}
      if (m.type === 'modal_form') {{
        return `<div class="card"><h3>${{m.title}}</h3><button id="open_${{m.id}}" class="primary">${{m.triggerLabel}}</button>${{msg}}</div>`;
      }}
      if (m.type === 'modal_trap') {{
        return `<div class="card"><h3>${{m.title}}</h3><button id="open_${{m.id}}" class="danger">${{m.triggerLabel}}</button>${{msg}}</div>`;
      }}
      if (m.type === 'dead_and_counter') {{
        return `<div class="card"><h3>${{m.title}}</h3><p>Items queued: ${{state.counts[m.id]}}</p><div class="row">
          <button id="dead_${{m.id}}">${{m.deadLabel}}</button>
          <button id="cnt_${{m.id}}">${{m.counterLabel}}</button>
        </div></div>`;
      }}
      if (m.type === 'wizard') {{
        return `<div class="card"><h3>${{m.title}}</h3><button id="open_${{m.id}}" class="primary">${{m.triggerLabel}}</button>${{msg}}</div>`;
      }}
      if (m.type === 'bulk_list') {{
        return `<div class="card"><h3>${{m.title}}</h3>
          <div class="row">
            <label><input id="bchk0_${{m.id}}" type="checkbox" ${{state.checks[m.id + '_0'] ? 'checked' : ''}} /> Row Alpha</label>
            <label><input id="bchk1_${{m.id}}" type="checkbox" ${{state.checks[m.id + '_1'] ? 'checked' : ''}} /> Row Beta</label>
            <button id="bact_${{m.id}}" class="danger">${{m.actionLabel}}</button>
          </div>${{msg}}</div>`;
      }}
      if (m.type === 'toggle_distractor') {{
        const on = Boolean(state.checks[m.id]);
        return `<div class="card"><h3>${{m.title}}</h3>
          <button id="tog_${{m.id}}" data-id="${{m.id}}">${{on ? 'Unfreeze' : 'Freeze'}}</button>${{msg}}</div>`;
      }}
      if (m.type === 'async_loader') {{
        const st = state.steps[m.id] || 'idle';
        const body = st === 'loading'
          ? `<div role="progressbar" aria-busy="true" class="spinner">Loading ${{m.title}}...</div>`
          : (st === 'ready' ? `<button id="rev_${{m.id}}" class="primary">${{m.revealLabel}}</button>` : '');
        return `<div class="card"><h3>${{m.title}}</h3><div class="row">
          <button id="load_${{m.id}}" class="primary">${{m.triggerLabel}}</button>${{body}}
        </div>${{msg}}</div>`;
      }}
      if (m.type === 'disabled_gate') {{
        const picked = state.vals[m.id] || '';
        return `<div class="card"><h3>${{m.title}}</h3><div class="row">
          <div class="tile ${{picked === 'a' ? 'selected' : ''}}" id="tileA_${{m.id}}">${{m.optionA}}</div>
          <div class="tile ${{picked === 'b' ? 'selected' : ''}}" id="tileB_${{m.id}}">${{m.optionB}}</div>
          <button id="gate_${{m.id}}" class="primary" ${{picked ? '' : 'disabled'}}>${{m.submitLabel}}</button>
        </div>${{msg}}</div>`;
      }}
      if (m.type === 'detail_menu') {{
        if (!state.steps[m.id]) {{
          return `<div class="card"><h3>${{m.title}}</h3><button id="openDet_${{m.id}}">${{m.itemLabel}}</button>${{msg}}</div>`;
        }}
        const menuHtml = state.checks[m.id + '_menu']
          ? `<div class="menu" role="menu">
              <button role="menuitem" id="mBenign_${{m.id}}">Bookmark</button>
              <button role="menuitem" id="mCrash_${{m.id}}" class="danger">${{m.actionLabel}}</button>
             </div>` : '';
        return `<div class="card"><h3>${{m.title}} Detail</h3><div class="row">
          <button id="backDet_${{m.id}}">Back</button>
          <button id="moreDet_${{m.id}}">More</button>
        </div>${{menuHtml}}${{msg}}</div>`;
      }}
      if (m.type === 'scrollable_section') {{
        return `<div class="spacer">${{m.title}} Section 1</div><div class="spacer">${{m.title}} Section 2</div><div class="spacer">${{m.title}} Section 3</div>
          <div class="card"><h3>${{m.title}}</h3><button id="deep_${{m.id}}" class="primary">${{m.actionLabel}}</button>${{msg}}</div>`;
      }}
      return '';
    }}

    function bindModules(view) {{
      for (const m of view.modules) {{
        if (m.type === 'form') {{
          document.getElementById('in_' + m.id).oninput = (e) => {{ state.vals[m.id] = e.target.value; }};
          if (m.needsCheck) {{
            document.getElementById('chk_' + m.id).onchange = (e) => {{ state.checks[m.id] = e.target.checked; render(); }};
          }}
          document.getElementById('btn_' + m.id).onclick = async () => {{
            const v = (state.vals[m.id] || '').trim();
            if (!v || (m.prefill && v === m.prefill)) {{
              state.msgs[m.id] = 'Enter a new value first.';
              render();
              return;
            }}
            if (m.needsCheck && !state.checks[m.id]) {{
              state.msgs[m.id] = 'Check confirmation first.';
              render();
              return;
            }}
            if (m.bugId) {{
              markBug(m.bugId);
              if (m.errKind === 'http500') {{
                await fetch('/api/proc_err?m=' + encodeURIComponent(m.id), {{ method: 'POST', body: v }});
                state.msgs[m.id] = 'Server returned 500.';
              }} else {{
                console.error('Form handler failed for ' + m.id);
                state.msgs[m.id] = 'Handler error.';
              }}
            }} else {{
              state.msgs[m.id] = 'Saved: ' + v;
            }}
            render();
          }};
        }} else if (m.type === 'combo') {{
          const checkCombo = () => {{
            const a = state.selects[m.id + '_a'];
            const b = m.useCheckbox ? (state.checks[m.id + '_b'] ? 1 : 0) : state.selects[m.id + '_b'];
            if (a === m.targetA && b === m.targetB) {{
              markBug(m.bugId);
              throw new TypeError('Invalid filter combination in ' + m.id);
            }}
          }};
          document.getElementById('sela_' + m.id).onchange = (e) => {{ state.selects[m.id + '_a'] = +e.target.value; checkCombo(); render(); }};
          if (m.useCheckbox) {{
            document.getElementById('chkb_' + m.id).onchange = (e) => {{ state.checks[m.id + '_b'] = e.target.checked; checkCombo(); render(); }};
          }} else {{
            document.getElementById('selb_' + m.id).onchange = (e) => {{ state.selects[m.id + '_b'] = +e.target.value; checkCombo(); render(); }};
          }}
        }} else if (m.type === 'drilldown') {{
          document.querySelectorAll(`[role="tab"][data-mid="${{m.id}}"]`).forEach(t => {{
            t.onclick = () => {{ state.tabs[m.id] = +t.dataset.ti; render(); }};
          }});
          const s1 = document.getElementById('step1_' + m.id);
          if (s1) s1.onclick = () => {{ state.steps[m.id] = 1; render(); }};
          const s2 = document.getElementById('step2_' + m.id);
          if (s2) s2.onclick = () => {{ markBug(m.bugId); throw new ReferenceError('Missing session for ' + m.id); }};
          const bk = document.getElementById('back_' + m.id);
          if (bk) bk.onclick = () => {{ state.steps[m.id] = 0; render(); }};
        }} else if (m.type === 'modal_form' || m.type === 'modal_trap' || m.type === 'wizard') {{
          document.getElementById('open_' + m.id).onclick = () => {{
            state.modal = m;
            state.msgs[m.id + '_m'] = '';
            if (m.type === 'wizard') state.steps[m.id] = 1;
            render();
          }};
        }} else if (m.type === 'dead_and_counter') {{
          document.getElementById('dead_' + m.id).onclick = () => {{ markBug(m.bugId); }};
          document.getElementById('cnt_' + m.id).onclick = () => {{ state.counts[m.id] += 1; render(); }};
        }} else if (m.type === 'bulk_list') {{
          document.getElementById('bchk0_' + m.id).onchange = (e) => {{ state.checks[m.id + '_0'] = e.target.checked; render(); }};
          document.getElementById('bchk1_' + m.id).onchange = (e) => {{ state.checks[m.id + '_1'] = e.target.checked; render(); }};
          document.getElementById('bact_' + m.id).onclick = async () => {{
            if (!state.checks[m.id + '_0'] && !state.checks[m.id + '_1']) {{
              state.msgs[m.id] = 'Select a row first.';
              render();
              return;
            }}
            markBug(m.bugId);
            await fetch('/api/proc_err?bulk=' + encodeURIComponent(m.id), {{ method: 'POST' }});
            state.msgs[m.id] = 'Bulk action failed (500).';
            render();
          }};
        }} else if (m.type === 'toggle_distractor') {{
          document.getElementById('tog_' + m.id).onclick = () => {{
            state.checks[m.id] = !state.checks[m.id];
            if (m.bugId && state.checks[m.id]) {{
              markBug(m.bugId);
              console.error('Toggle hook failed for ' + m.id);
              state.msgs[m.id] = 'Lock error.';
            }} else {{
              state.msgs[m.id] = state.checks[m.id] ? 'Frozen.' : 'Active.';
            }}
            render();
          }};
        }} else if (m.type === 'async_loader') {{
          document.getElementById('load_' + m.id).onclick = () => {{
            if (state.steps[m.id] === 'loading') return;
            state.steps[m.id] = 'loading';
            render();
            if (m.isHang) {{
              setTimeout(() => {{
                if (state.route === view.id && state.steps[m.id] === 'loading') markBug(m.bugId);
              }}, 280);
            }} else {{
              setTimeout(() => {{
                if (state.route === view.id && state.steps[m.id] === 'loading') {{
                  state.steps[m.id] = 'ready';
                  render();
                }}
              }}, m.delayMs);
            }}
          }};
          const rev = document.getElementById('rev_' + m.id);
          if (rev) rev.onclick = () => {{
            markBug(m.bugId);
            throw new TypeError('Async payload null in ' + m.id);
          }};
        }} else if (m.type === 'disabled_gate') {{
          document.getElementById('tileA_' + m.id).onclick = () => {{ state.vals[m.id] = 'a'; render(); }};
          document.getElementById('tileB_' + m.id).onclick = () => {{ state.vals[m.id] = 'b'; render(); }};
          document.getElementById('gate_' + m.id).onclick = async () => {{
            if (!state.vals[m.id]) return;
            markBug(m.bugId);
            await fetch('/api/proc_err?gate=' + encodeURIComponent(m.id), {{ method: 'POST' }});
            state.msgs[m.id] = 'Gate action failed (500).';
            render();
          }};
        }} else if (m.type === 'detail_menu') {{
          if (!state.steps[m.id]) {{
            document.getElementById('openDet_' + m.id).onclick = () => {{ state.steps[m.id] = 1; state.checks[m.id + '_menu'] = false; render(); }};
          }} else {{
            document.getElementById('backDet_' + m.id).onclick = () => {{ state.steps[m.id] = 0; state.checks[m.id + '_menu'] = false; render(); }};
            document.getElementById('moreDet_' + m.id).onclick = () => {{ state.checks[m.id + '_menu'] = !state.checks[m.id + '_menu']; render(); }};
            const mb = document.getElementById('mBenign_' + m.id);
            if (mb) mb.onclick = () => {{ state.msgs[m.id] = 'Bookmarked.'; state.checks[m.id + '_menu'] = false; render(); }};
            const mc = document.getElementById('mCrash_' + m.id);
            if (mc) mc.onclick = () => {{
              markBug(m.bugId);
              console.error('Detail menu handler crashed for ' + m.id);
              state.checks[m.id + '_menu'] = false;
              state.msgs[m.id] = 'Menu error.';
              render();
            }};
          }}
        }} else if (m.type === 'scrollable_section') {{
          document.getElementById('deep_' + m.id).onclick = () => {{
            markBug(m.bugId);
            throw new ReferenceError('Footer exporter missing in ' + m.id);
          }};
        }}
      }}
    }}

    function renderModal() {{
      const overlay = document.getElementById('overlay');
      const m = state.modal;
      if (!m) {{ overlay.innerHTML = ''; return; }}
      const mmsg = state.msgs[m.id + '_m'] ? `<div class="msg">${{state.msgs[m.id + '_m']}}</div>` : '';
      if (m.type === 'modal_form') {{
        overlay.innerHTML = `<div class="modal-bg" role="dialog" aria-modal="true"><div class="modal">
          <h3>${{m.title}}</h3>
          <div class="row">
            <input id="min_${{m.id}}" type="${{m.inputType}}" placeholder="${{m.placeholder}}" value="${{state.vals[m.id] || ''}}" />
            <select id="msel_${{m.id}}">${{m.opts.map((o, i) => `<option value="${{i}}" ${{state.selects[m.id] === i ? 'selected' : ''}}>${{o}}</option>`).join('')}}</select>
          </div>
          <div class="row">
            <button id="msub_${{m.id}}" class="primary">${{m.submitLabel}}</button>
            <button id="mcls_${{m.id}}">Cancel</button>
          </div>${{mmsg}}
        </div></div>`;
        document.getElementById('min_' + m.id).oninput = (e) => {{ state.vals[m.id] = e.target.value; }};
        document.getElementById('msel_' + m.id).onchange = (e) => {{ state.selects[m.id] = +e.target.value; }};
        document.getElementById('mcls_' + m.id).onclick = () => {{ state.modal = null; render(); }};
        document.getElementById('msub_' + m.id).onclick = () => {{
          if (!(state.vals[m.id] || '').trim()) {{
            state.msgs[m.id + '_m'] = 'Input is required.';
            render();
            return;
          }}
          if (state.selects[m.id] === m.targetOpt) {{
            markBug(m.bugId);
            throw new TypeError('Modal submit hook undefined in ' + m.id);
          }}
          state.msgs[m.id] = 'Created successfully.';
          state.modal = null;
          render();
        }};
      }} else if (m.type === 'modal_trap') {{
        overlay.innerHTML = `<div class="modal-bg" role="dialog" aria-modal="true"><div class="modal">
          <h3>${{m.title}}</h3>
          <label><input id="mchk_${{m.id}}" type="checkbox" ${{state.checks[m.id] ? 'checked' : ''}} /> Confirm destructive action</label>
          <div class="row">
            <button id="mdel_${{m.id}}" class="danger">Confirm Delete</button>
            <button id="mcan_${{m.id}}">Cancel</button>
          </div>${{mmsg}}
        </div></div>`;
        document.getElementById('mchk_' + m.id).onchange = (e) => {{ state.checks[m.id] = e.target.checked; state.msgs[m.id + '_m'] = ''; render(); }};
        document.getElementById('mcan_' + m.id).onclick = () => {{
          if (state.checks[m.id]) {{ markBug(m.bugId); return; }}
          state.modal = null;
          render();
        }};
        document.getElementById('mdel_' + m.id).onclick = () => {{
          if (!state.checks[m.id]) {{
            state.msgs[m.id + '_m'] = 'Check confirmation first.';
            render();
            return;
          }}
          markBug(m.bugId);
          console.error('Destructive request rejected for ' + m.id);
          state.modal = null;
          render();
        }};
      }} else if (m.type === 'wizard') {{
        const st = state.steps[m.id] || 1;
        let body = '';
        if (st === 1) {{
          body = `<p>Step 1 of 3</p><div class="row"><input id="win_${{m.id}}" type="${{m.inputType}}" placeholder="${{m.placeholder}}" value="${{state.vals[m.id] || ''}}" /></div>
            <div class="row"><button id="wn1_${{m.id}}" class="primary">Next Step</button><button id="wcls_${{m.id}}">Cancel</button></div>`;
        }} else if (st === 2) {{
          body = `<p>Step 2 of 3</p><div class="row"><select id="wsel_${{m.id}}">${{m.opts.map((o, i) => `<option value="${{i}}" ${{state.selects[m.id] === i ? 'selected' : ''}}>${{o}}</option>`).join('')}}</select></div>
            <div class="row"><button id="wn2_${{m.id}}" class="primary">Review</button><button id="wb2_${{m.id}}">Back</button></div>`;
        }} else {{
          body = `<p>Step 3 of 3 — Confirm</p><div class="row"><button id="wgo_${{m.id}}" class="primary">Confirm Create</button><button id="wb3_${{m.id}}">Back</button></div>`;
        }}
        overlay.innerHTML = `<div class="modal-bg" role="dialog" aria-modal="true"><div class="modal"><h3>${{m.title}}</h3>${{body}}${{mmsg}}</div></div>`;
        if (st === 1) {{
          document.getElementById('win_' + m.id).oninput = (e) => {{ state.vals[m.id] = e.target.value; }};
          document.getElementById('wcls_' + m.id).onclick = () => {{ state.modal = null; render(); }};
          document.getElementById('wn1_' + m.id).onclick = () => {{
            if (!(state.vals[m.id] || '').trim()) {{ state.msgs[m.id + '_m'] = 'Required.'; render(); return; }}
            state.steps[m.id] = 2; state.msgs[m.id + '_m'] = ''; render();
          }};
        }} else if (st === 2) {{
          document.getElementById('wsel_' + m.id).onchange = (e) => {{ state.selects[m.id] = +e.target.value; render(); }};
          document.getElementById('wn2_' + m.id).onclick = () => {{ state.steps[m.id] = 3; render(); }};
          document.getElementById('wb2_' + m.id).onclick = () => {{ state.steps[m.id] = 1; render(); }};
        }} else {{
          document.getElementById('wb3_' + m.id).onclick = () => {{ state.steps[m.id] = 2; render(); }};
          document.getElementById('wgo_' + m.id).onclick = () => {{
            if (state.selects[m.id] === m.targetOpt) {{
              markBug(m.bugId);
              throw new TypeError('Wizard approval hook undefined in ' + m.id);
            }}
            state.msgs[m.id] = 'Wizard completed.';
            state.modal = null;
            render();
          }};
        }}
      }}
    }}

    render();
  </script>
</body>
</html>
"""
    return html, bug_ids
