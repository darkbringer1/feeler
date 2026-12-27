"""Playwright-backed RL environment over structured DOM/Accessibility features (v2: WAIT, SCROLL, async loading)."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import numpy as np
from playwright.sync_api import Browser, Page, Playwright, sync_playwright

from feeler.server import LocalAppServer

FEATURE_DIM = 32
MAX_ELEMENTS = 96

_EXTRACT_JS = """
() => {
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 720;

  const selector = 'button, a[href], input, select, textarea, [role="button"], [role="tab"], [role="checkbox"], [role="menuitem"], [role="switch"], [tabindex="0"]';

  // Detect active loading indicators (aria-busy, progressbar, spinner classes, or loading copy).
  const loadingNodes = Array.from(document.querySelectorAll('[aria-busy="true"], [role="progressbar"], [data-loading="true"], .spinner, .loading'));
  let isLoading = false;
  for (const el of loadingNodes) {
    const st = window.getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) continue;
    const r = el.getBoundingClientRect();
    if (r.width >= 2 && r.height >= 2) {
      isLoading = true;
      break;
    }
  }

  function collectClickable(container) {
    const picked = [];
    const seen = new Set();

    const tryAdd = (el) => {
      if (seen.has(el)) return;
      const style = window.getComputedStyle(el);
      if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0) return;
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return;
      if (el.disabled || el.getAttribute('aria-disabled') === 'true') return;
      if (el.tagName.toLowerCase() === 'a') {
        const href = el.getAttribute('href') || '';
        if (/^(mailto:|tel:|javascript:)/i.test(href)) return;
        try {
          const resolved = new URL(href, window.location.href);
          if (resolved.origin !== window.location.origin) return;
        } catch {
          return;
        }
      }
      seen.add(el);
      const inViewport = r.bottom >= 0 && r.top <= vh && r.right >= 0 && r.left <= vw;
      picked.push({ el, r, inViewport });
    };

    for (const el of container.querySelectorAll(selector)) {
      tryAdd(el);
    }

    // Fallback for real-world React/Vue apps that attach onClick to cursor:pointer divs/lis (cards, menu items).
    for (const el of container.querySelectorAll('div, li, span, label')) {
      if (seen.has(el)) continue;
      if (el.querySelector(selector)) continue;
      const style = window.getComputedStyle(el);
      if (style.cursor !== 'pointer') continue;
      const parent = el.parentElement;
      if (parent && window.getComputedStyle(parent).cursor === 'pointer' && seen.has(parent)) continue;
      const txt = (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '').trim();
      if (!txt || txt.length > 80) continue;
      tryAdd(el);
    }
    return picked;
  }

  const modals = Array.from(document.querySelectorAll('[role="dialog"], [aria-modal="true"]'))
    .filter(el => {
      const st = window.getComputedStyle(el);
      if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
      const r = el.getBoundingClientRect();
      if (r.width < 20 || r.height < 20) return false;
      return collectClickable(el).length > 0;
    });
  const inModal = modals.length > 0;
  const root = inModal ? modals[modals.length - 1] : document.body;

  // Check if content extends below the current viewport (not in a non-scrollable modal).
  const docEl = document.documentElement;
  const scrollY = window.scrollY || docEl.scrollTop || 0;
  const maxScroll = Math.max(0, (docEl.scrollHeight || document.body.scrollHeight || vh) - vh);
  const canScrollDown = !inModal && (maxScroll - scrollY) > 40;
  const scrollBucket = Math.floor(scrollY / Math.max(vh * 0.6, 1));

  // Only expose elements currently visible in the viewport (realistic user view; requires SCROLL_DOWN to reach below-the-fold!).
  const allNodes = collectClickable(root);
  const visibleNodes = allNodes.filter(n => n.inViewport);

  // Track which parent containers currently hold an empty text input or unmodified select.
  const containerHasUnfilled = new Set();
  for (const { el } of visibleNodes) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const isEmptyText = (tag === 'input' && !['checkbox', 'radio', 'button', 'submit'].includes(type) && !(el.value || '').trim())
      || (tag === 'textarea' && !(el.value || '').trim());
    const isDefaultSelect = tag === 'select' && el.selectedIndex === 0 && el.options.length > 1;
    const isUnchecked = tag === 'input' && type === 'checkbox' && !el.checked;
    if (isEmptyText || isDefaultSelect || isUnchecked) {
      const container = el.closest('.modal, .card, .panel, form, main') || root;
      containerHasUnfilled.add(container);
    }
  }

  const elements = [];
  document.querySelectorAll('[data-feeler-idx]').forEach(el => el.removeAttribute('data-feeler-idx'));
  for (let i = 0; i < visibleNodes.length; i++) {
    const { el, r } = visibleNodes[i];
    el.setAttribute('data-feeler-idx', String(i));
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const roleAttr = (el.getAttribute('role') || '').toLowerCase();

    let role = 'other';
    if (roleAttr === 'tab') role = 'tab';
    else if (tag === 'button' || roleAttr === 'button' || roleAttr === 'menuitem' || (tag === 'input' && ['button', 'submit'].includes(type))) role = 'button';
    else if (tag === 'a') role = 'link';
    else if (tag === 'select') role = 'select';
    else if ((tag === 'input' && type === 'checkbox') || roleAttr === 'checkbox' || roleAttr === 'switch') role = 'checkbox';
    else if (tag === 'input' || tag === 'textarea') role = 'text_input';

    const label = (
      el.getAttribute('aria-label') ||
      el.innerText ||
      el.getAttribute('placeholder') ||
      el.closest('label')?.innerText ||
      el.id ||
      ''
    ).trim().replace(/\\s+/g, ' ').slice(0, 64);

    const cls = (el.className || '').toString().toLowerCase();
    const lowerLabel = label.toLowerCase();

    const isPrimary = cls.includes('primary') || /submit|save|confirm|place|create|apply|upgrade|test|order|export|purge|delete|provision|generate|escalate/.test(lowerLabel);
    const isDanger = cls.includes('danger') || /delete|purge|remove|destroy|danger/.test(lowerLabel);
    const isCancel = /cancel|close|back/.test(lowerLabel);
    const isNav = Boolean(el.closest('header, nav, aside')) || role === 'tab';
    const isActive = cls.includes('active') || el.getAttribute('aria-selected') === 'true' || Boolean(el.checked);

    let isEmptyInput = false;
    let valueStr = '';
    if (role === 'text_input') {
      valueStr = (el.value || '').trim();
      isEmptyInput = valueStr.length === 0;
    } else if (role === 'select') {
      valueStr = String(el.selectedIndex);
      isEmptyInput = el.selectedIndex === 0 && el.options.length > 1;
    } else if (role === 'checkbox') {
      valueStr = el.checked ? '1' : '0';
      isEmptyInput = !el.checked;
    }

    const container = el.closest('.modal, .card, .panel, form, main') || root;
    const hasUnfilledSibling = (role === 'button') && containerHasUnfilled.has(container);

    const normLabel = lowerLabel.replace(/\\d+/g, '#');
    const dataKey = el.dataset.route || el.dataset.view || el.dataset.tab || el.dataset.id || el.dataset.idx || '';
    const stableAnchor = el.id || (dataKey ? `${cls.split(/\\s+/)[0] || tag}:${dataKey}` : '');
    const sig = [
      inModal ? 'M' : 'P',
      role,
      stableAnchor || normLabel.slice(0, 32),
    ].join('|');

    elements.push({
      idx: i,
      sig,
      role,
      tag,
      inputType: type,
      label,
      value: valueStr,
      placeholder: (el.getAttribute('placeholder') || ''),
      cx: Math.min(Math.max((r.left + r.width * 0.5) / vw, 0.0), 1.0),
      cy: Math.min(Math.max((r.top + r.height * 0.5) / vh, 0.0), 1.0),
      w: Math.min(r.width / vw, 1.0),
      h: Math.min(r.height / vh, 1.0),
      isPrimary,
      isDanger,
      isCancel,
      isNav,
      inModal,
      isEmptyInput,
      isActive,
      hasUnfilledSibling,
      isWait: false,
      isScroll: false,
    });
  }

  const heading = (root.querySelector('h1, h2, h3')?.innerText || '').trim().slice(0, 64);
  const rawBodyText = (root.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 600);
  const normBodyText = rawBodyText.replace(/(?<!-)\\b[1-9]\\d*\\b/g, '#');
  const elemStateDigest = elements.map(e => {
    const normVal = e.role === 'text_input' ? (e.isEmptyInput ? '0' : '1') : e.value;
    return `${e.sig}=${normVal}:${e.isActive ? 1 : 0}`;
  }).join(';');

  return {
    inModal,
    isLoading,
    canScrollDown,
    scrollBucket,
    heading,
    url: window.location.href,
    domDigest: `${inModal}|${isLoading}|${scrollBucket}|${heading}|${normBodyText}|${elemStateDigest}`,
    rawDigest: `${inModal}|${isLoading}|${scrollBucket}|${heading}|${rawBodyText}|${elements.map(e => `${e.sig}=${e.value}:${e.isActive ? 1 : 0}`).join(';')}`,
    elements,
  };
}
"""

_ACT_JS = """
({ idx, role, inputType, placeholder, currentValue, fillCount }) => {
  const el = document.querySelector(`[data-feeler-idx="${idx}"]`);
  if (!el) return { ok: false, reason: 'missing' };

  if (role === 'text_input') {
    const ph = (placeholder || '').toLowerCase();
    let val = 'feeler-test';
    if (fillCount >= 1) {
      // On repeat fills, fuzz edge-case values (negative numbers, special chars) to surface validation bugs.
      if (inputType === 'number' || ph.includes('amount') || ph.includes('budget') || ph.includes('limit')) {
        val = '-50';
      } else if (inputType === 'email' || ph.includes('email')) {
        val = 'edge+test@example.test';
      } else {
        val = 'feeler-alt';
      }
    } else if (inputType === 'email' || ph.includes('email')) {
      val = 'alex@example.test';
    } else if (inputType === 'number' || ph.includes('amount') || ph.includes('budget') || ph.includes('limit')) {
      val = '250';
    } else if (inputType === 'url' || ph.includes('http') || ph.includes('url') || ph.includes('webhook')) {
      val = 'https://hooks.example.test/feeler';
    } else if (ph.includes('coupon') || ph.includes('code') || ph.includes('promo')) {
      val = 'SAVE20';
    } else if (ph.includes('address')) {
      val = '42 Market St';
    } else if (ph.includes('search') || ph.includes('filter')) {
      val = 'a';
    }
    el.focus();
    const proto = el.tagName.toLowerCase() === 'textarea'
      ? window.HTMLTextAreaElement.prototype
      : window.HTMLInputElement.prototype;
    const nativeSetter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (nativeSetter) nativeSetter.call(el, val);
    else el.value = val;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return { ok: true, kind: 'fill', val };
  }

  if (role === 'select') {
    if (el.options && el.options.length > 0) {
      el.selectedIndex = (el.selectedIndex + 1) % el.options.length;
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return { ok: true, kind: 'select', selectedIndex: el.selectedIndex };
    }
    return { ok: false, reason: 'no_options' };
  }

  if (el.tagName.toLowerCase() === 'a' && el.getAttribute('target') === '_blank') {
    el.removeAttribute('target');
  }
  el.click();
  return { ok: true, kind: 'click' };
}
"""

_ROLES = ("button", "link", "text_input", "checkbox", "select", "tab", "other")
_ROLE_TO_IDX = {r: i for i, r in enumerate(_ROLES)}


@dataclass
class StepInfo:
    screen_sig: str
    num_elements: int
    dom_changed: bool
    new_state: bool
    new_failures: list[str]
    raw_failures: list[str]
    total_unique_states: int
    total_unique_failures: int
    seeded_bugs_hit: set[str]
    action_label: str
    action_detail: str
    page_url: str


@dataclass
class ElementStats:
    clicks: int = 0
    changes: int = 0
    last_step: int = -10_000


def _virtual_wait_elem() -> dict[str, Any]:
    return {
        "idx": -1,
        "sig": "V|wait|wait",
        "role": "other",
        "tag": "virtual",
        "inputType": "",
        "label": "WAIT",
        "value": "",
        "placeholder": "",
        "cx": 0.5,
        "cy": 0.5,
        "w": 0.0,
        "h": 0.0,
        "isPrimary": False,
        "isDanger": False,
        "isCancel": False,
        "isNav": False,
        "inModal": False,
        "isEmptyInput": False,
        "isActive": False,
        "hasUnfilledSibling": False,
        "isWait": True,
        "isScroll": False,
    }


def _virtual_scroll_elem() -> dict[str, Any]:
    return {
        "idx": -2,
        "sig": "V|scroll|scroll_down",
        "role": "other",
        "tag": "virtual",
        "inputType": "",
        "label": "SCROLL_DOWN",
        "value": "",
        "placeholder": "",
        "cx": 0.5,
        "cy": 0.95,
        "w": 1.0,
        "h": 0.05,
        "isPrimary": False,
        "isDanger": False,
        "isCancel": False,
        "isNav": False,
        "inModal": False,
        "isEmptyInput": False,
        "isActive": False,
        "hasUnfilledSibling": False,
        "isWait": False,
        "isScroll": True,
    }


class PlaywrightUIEnv:
    """Fast Playwright UI environment with WAIT / SCROLL_DOWN actions, loading awareness, and infinite-spinner detection."""

    def __init__(
        self,
        app_name: str = "shop",
        apps_dir: Path | None = None,
        max_steps: int = 60,
        max_elements: int = MAX_ELEMENTS,
        seed: int = 0,
        target_url: str | None = None,
        settle_ms: int | None = None,
        wait_step_ms: int | None = None,
    ) -> None:
        self.app_name = app_name
        self.apps_dir = apps_dir or (Path(__file__).resolve().parent.parent / "apps")
        self.max_steps = max_steps
        self.max_elements = max_elements
        self._proc_seed = seed
        self.target_url = target_url
        self.settle_ms = settle_ms if settle_ms is not None else (45 if target_url else 8)
        self.wait_step_ms = wait_step_ms if wait_step_ms is not None else (500 if target_url else 180)

        self._server: LocalAppServer | None = None
        if target_url is not None:
            self._url = target_url
            self._base_origin = self._origin_of(target_url)
        else:
            self._server = LocalAppServer(self.apps_dir)
            self._server.start()
            self._url = self._server.url_for(app_name, proc_seed=self._proc_seed)
            self._base_origin = self._server.base_url

        self._pw: Playwright = sync_playwright().start()
        self._browser: Browser = self._launch_browser()
        self._context = self._browser.new_context(
            viewport={"width": 1280, "height": 720},
            reduced_motion="reduce",
        )
        self._page: Page = self._context.new_page()

        self._step_failures: list[str] = []
        self._step_raw_failures: list[str] = []
        self._step_http_requests: int = 0
        self._in_flight_requests: int = 0
        self._attach_listeners()

        # Episode state
        self._step_idx = 0
        self._visited_states: dict[str, int] = {}
        self._elem_stats: dict[str, ElementStats] = {}
        self._seen_elem_sigs: set[str] = set()
        self._discovered_failures: set[str] = set()
        self._recent_screens: list[str] = []
        self._consecutive_loading_waits = 0
        self._last_action_changed = False
        self._current_snapshot: dict[str, Any] = {}
        self._current_elements: list[dict[str, Any]] = []
        self._current_screen_sig: str = ""

    @staticmethod
    def _origin_of(url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    def _launch_browser(self) -> Browser:
        try:
            return self._pw.chromium.launch(headless=True)
        except Exception:
            cache = Path.home() / "Library" / "Caches" / "ms-playwright"
            candidates = sorted(
                cache.glob("chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"),
                reverse=True,
            )
            for exe in candidates:
                try:
                    return self._pw.chromium.launch(headless=True, executable_path=str(exe))
                except Exception:
                    continue
            return self._pw.chromium.launch(headless=True, channel="chrome")

    def _attach_listeners(self) -> None:
        def on_pageerror(err: Exception) -> None:
            msg = str(err).splitlines()[0][:160]
            self._step_failures.append(f"pageerror:{msg[:120]}")
            self._step_raw_failures.append(f"pageerror:{msg}")

        def on_console(msg: Any) -> None:
            if msg.type == "error":
                text = msg.text.splitlines()[0][:160]
                norm = re.sub(r"-?\d+", "#", text[:120])
                self._step_failures.append(f"console:{norm}")
                self._step_raw_failures.append(f"console:{text}")

        def on_request(_req: Any) -> None:
            self._in_flight_requests += 1

        def on_request_done(_req: Any) -> None:
            self._in_flight_requests = max(0, self._in_flight_requests - 1)

        def on_response(resp: Any) -> None:
            self._step_http_requests += 1
            if resp.status >= 500:
                path = resp.url.split("?")[0].replace(self._base_origin, "")
                self._step_failures.append(f"http{resp.status}:{path}")
                self._step_raw_failures.append(f"http{resp.status}:{resp.url}")

        self._page.on("pageerror", on_pageerror)
        self._page.on("console", on_console)
        self._page.on("request", on_request)
        self._page.on("requestfinished", on_request_done)
        self._page.on("requestfailed", on_request_done)
        self._page.on("response", on_response)

    def _hash_digest(self, digest: str) -> str:
        return hashlib.sha1(digest.encode("utf-8")).hexdigest()[:16]

    def _observe(self) -> tuple[np.ndarray, np.ndarray]:
        snap = self._page.evaluate(_EXTRACT_JS)
        self._current_snapshot = snap

        is_loading = bool(snap.get("isLoading", False)) or self._in_flight_requests > 0
        can_scroll = bool(snap.get("canScrollDown", False))

        # Reserve up to 2 slots for virtual meta-actions (WAIT when loading or always available, SCROLL_DOWN when scrollable).
        virtuals: list[dict[str, Any]] = []
        if is_loading:
            virtuals.append(_virtual_wait_elem())
        if can_scroll:
            virtuals.append(_virtual_scroll_elem())

        max_real = self.max_elements - len(virtuals)
        elems = snap["elements"][:max_real] + virtuals
        self._current_elements = elems
        self._current_screen_sig = self._hash_digest(snap["domDigest"])

        if self._visited_states.get(self._current_screen_sig, 0) == 0:
            self._visited_states[self._current_screen_sig] = 1

        curr_sigs = {e["sig"] for e in elems}
        obs = np.zeros((self.max_elements, FEATURE_DIM), dtype=np.float32)
        mask = np.zeros((self.max_elements,), dtype=np.bool_)

        screen_visit_feat = min(math.log1p(self._visited_states.get(self._current_screen_sig, 1)) / 3.0, 1.0)
        in_modal_feat = 1.0 if snap["inModal"] else 0.0
        step_ratio = self._step_idx / max(self.max_steps, 1)
        last_changed_feat = 1.0 if self._last_action_changed else 0.0
        loading_feat = 1.0 if is_loading else 0.0
        scroll_feat = 1.0 if can_scroll else 0.0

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
            obs[i, 30] = loading_feat
            obs[i, 31] = scroll_feat

        self._seen_elem_sigs.update(curr_sigs)
        return obs, mask

    def reset(self) -> tuple[np.ndarray, np.ndarray]:
        self._step_idx = 0
        self._visited_states.clear()
        self._elem_stats.clear()
        self._seen_elem_sigs.clear()
        self._discovered_failures.clear()
        self._recent_screens.clear()
        self._consecutive_loading_waits = 0
        self._last_action_changed = False
        self._step_failures.clear()
        self._step_raw_failures.clear()
        self._step_http_requests = 0
        self._in_flight_requests = 0

        if self.target_url is None and self.app_name == "procedural" and self._server is not None:
            self._proc_seed += 1
            self._url = self._server.url_for("procedural", proc_seed=self._proc_seed)

        self._page.goto(self._url, wait_until="domcontentloaded")
        if self.target_url is not None:
            try:
                self._page.wait_for_selector(
                    "button, a[href], input, select, textarea, [role='button'], [role='tab']",
                    timeout=10000,
                )
            except Exception:
                pass
            self._page.wait_for_timeout(max(self.settle_ms, 200))
        return self._observe()

    def current_elements(self) -> list[dict[str, Any]]:
        return self._current_elements

    def element_click_counts(self) -> list[int]:
        return [self._elem_stats.get(e["sig"], ElementStats()).clicks for e in self._current_elements]

    def seeded_bugs_hit(self) -> set[str]:
        """Ground-truth benchmark metric ONLY — never fed to the policy or reward."""
        bugs = self._page.evaluate("() => Array.from(window.__feeler_bugs || [])")
        return set(bugs)

    def step(self, action_idx: int) -> tuple[np.ndarray, np.ndarray, float, bool, StepInfo]:
        assert 0 <= action_idx < len(self._current_elements), f"Invalid action {action_idx}"
        elem = self._current_elements[action_idx]
        sig = elem["sig"]
        prev_raw_digest = self._current_snapshot["rawDigest"]
        prev_loading = bool(self._current_snapshot.get("isLoading", False)) or self._in_flight_requests > 0

        self._step_failures.clear()
        self._step_raw_failures.clear()
        self._step_http_requests = 0

        was_never_clicked = sig not in self._elem_stats
        prior_clicks = self._elem_stats[sig].clicks if sig in self._elem_stats else 0

        is_wait = bool(elem.get("isWait", False))
        is_scroll = bool(elem.get("isScroll", False))

        if is_wait:
            self._page.wait_for_timeout(self.wait_step_ms)
            act_res: dict[str, Any] = {"ok": True, "kind": "wait", "ms": self.wait_step_ms}
        elif is_scroll:
            self._page.evaluate("() => window.scrollBy(0, Math.round(window.innerHeight * 0.7))")
            self._page.wait_for_timeout(self.settle_ms)
            act_res = {"ok": True, "kind": "scroll"}
        else:
            self._consecutive_loading_waits = 0
            act_res = self._page.evaluate(
                _ACT_JS,
                {
                    "idx": elem["idx"],
                    "role": elem["role"],
                    "inputType": elem["inputType"],
                    "placeholder": elem["placeholder"],
                    "currentValue": elem["value"],
                    "fillCount": prior_clicks,
                },
            )
            self._page.wait_for_timeout(self.settle_ms)

        if self.target_url is not None and not self._page.url.startswith(self._base_origin):
            self._page.goto(self._url, wait_until="domcontentloaded")
            self._page.wait_for_timeout(self.settle_ms)

        self._step_idx += 1

        next_snap = self._page.evaluate(_EXTRACT_JS)
        next_digest = next_snap["domDigest"]
        next_screen_sig = self._hash_digest(next_digest)
        next_loading = bool(next_snap.get("isLoading", False)) or self._in_flight_requests > 0
        dom_changed = next_snap["rawDigest"] != prev_raw_digest

        # Detect infinite loading spinner: waited twice consecutively while loading never cleared or changed.
        if is_wait and prev_loading and next_loading and not dom_changed:
            self._consecutive_loading_waits += 1
            if self._consecutive_loading_waits >= 2:
                hang_sig = f"hang:{next_snap.get('heading') or 'spinner'}"
                self._step_failures.append(hang_sig)
                self._step_raw_failures.append(f"hang:infinite loading spinner on '{next_snap.get('heading') or 'page'}'")
        elif not next_loading:
            self._consecutive_loading_waits = 0

        # Detect dead interactive control (never flag while async loading/network activity is in flight).
        is_dead_control = (
            not is_wait
            and not is_scroll
            and not dom_changed
            and not next_loading
            and self._step_http_requests == 0
            and self._in_flight_requests == 0
            and not self._step_failures
            and elem["role"] in ("button", "link")
            and not elem["isActive"]
            and not elem["isNav"]
        )
        if is_dead_control:
            dead_sig = f"dead:{sig}"
            self._step_failures.append(dead_sig)
            self._step_raw_failures.append(f"dead:{elem['role']} '{elem['label']}' produced no UI/network effect")

        st = self._elem_stats.setdefault(sig, ElementStats())
        st.clicks += 1
        st.last_step = self._step_idx
        if dom_changed:
            st.changes += 1
        self._last_action_changed = dom_changed

        # Failure-weighted reward with explicit loading-wait credit.
        reward = -0.04

        new_state = next_screen_sig not in self._visited_states
        self._visited_states[next_screen_sig] = self._visited_states.get(next_screen_sig, 0) + 1
        if new_state:
            reward += 0.35
        elif was_never_clicked and dom_changed:
            reward += 0.15

        # Extra bonus when waiting on a spinner actually finishes loading and reveals resolved UI!
        if is_wait and prev_loading and not next_loading and dom_changed:
            reward += 0.65

        new_failures: list[str] = []
        new_raw_failures: list[str] = []
        for idx_f, f in enumerate(self._step_failures):
            if f not in self._discovered_failures:
                self._discovered_failures.add(f)
                new_failures.append(f)
                new_raw_failures.append(
                    self._step_raw_failures[idx_f] if idx_f < len(self._step_raw_failures) else f
                )
                reward += 2.2 if f.startswith("dead:") else 5.0

        if not dom_changed and not new_failures:
            # First WAIT while loading is investigating whether it's slow vs stuck — don't punish it harshly.
            if not (is_wait and prev_loading and self._consecutive_loading_waits == 1):
                reward -= 0.20
        elif not new_state and not new_failures and next_screen_sig in self._recent_screens[-3:]:
            reward -= 0.12

        self._recent_screens.append(next_screen_sig)
        if len(self._recent_screens) > 6:
            self._recent_screens.pop(0)

        obs, mask = self._observe()
        done = self._step_idx >= self.max_steps or not bool(mask.any())

        kind = act_res.get("kind", "click") if isinstance(act_res, dict) else "click"
        if kind == "wait":
            action_detail = f"wait {self.wait_step_ms}ms (loading)"
        elif kind == "scroll":
            action_detail = "scroll down"
        elif kind == "fill":
            action_detail = f"fill {elem['role']} '{elem['label']}' = {act_res.get('val')!r}"
        elif kind == "select":
            action_detail = f"select {elem['role']} '{elem['label']}' -> option #{act_res.get('selectedIndex')}"
        else:
            action_detail = f"click {elem['role']} '{elem['label']}'"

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
            page_url=self._page.url,
        )
        return obs, mask, float(reward), done, info

    def close(self) -> None:
        self._context.close()
        self._browser.close()
        self._pw.stop()
        if self._server is not None:
            self._server.stop()
