// Live pages. Every change to your data bumps a counter on the server; open pages ask for it now and then
// (/api/changes, a tiny request) and, when it moved, fetch the page again and swap in only what changed.
// So a session Claude plans while the Today page is open just appears, with no reload.
//
// Left alone during a swap: anything marked data-live-skip (parts scripts manage, like the timer's goals),
// the field you are typing in, forms with unsaved input, and which foldable sections are open.
//
// One-click forms (data-quick) are sent with fetch here, then the page refreshes the same way.
"use strict";
(() => {
  const UI = window.PomodoroUI;
  const meta = document.querySelector('meta[name="data-version"]');
  if (!meta) return;
  const CSRF = document.querySelector('meta[name="csrf-token"]').content;
  let known = Number(meta.content) || 0;
  let lastInput = Date.now(), timer = null, busy = false, stopped = false, asleep = false;
  // Every 15 s while you use the page, every minute after 10 idle minutes, and not at all after 30 idle minutes
  // (unless a timer runs): an open, forgotten tab shouldn't keep the database awake. Any click or key wakes it up.
  const ACTIVE_MS = 15000, IDLE_MS = 60000, IDLE_AFTER = 10 * 60000, SLEEP_AFTER = 30 * 60000;

  // ---------- polling ----------

  function timerRunning() {
    try { const d = JSON.parse(localStorage.getItem("pomodoro:v2") || "{}").display; return !!(d && d.running); } catch { return false; }
  }
  function schedule() {
    clearTimeout(timer);
    if (stopped || document.visibilityState !== "visible") return;
    const quiet = Date.now() - lastInput, running = timerRunning();
    if (quiet > SLEEP_AFTER && !running) { asleep = true; return; }
    timer = setTimeout(check, quiet > IDLE_AFTER && !running ? IDLE_MS : ACTIVE_MS);
  }
  async function check() {
    if (busy) return schedule();
    try {
      const res = await fetch("/api/changes", { credentials: "same-origin", cache: "no-store" });
      if (res.status === 401) { stopped = true; return; }
      if (res.ok) {
        const { v } = await res.json();
        if (typeof v === "number" && v !== known) { known = v; await changed(true); }
      }
    } catch { /* offline or waking up: try again later */ }
    schedule();
  }
  for (const ev of ["pointerdown", "keydown", "scroll", "focus"]) addEventListener(ev, () => {
    lastInput = Date.now();
    if (asleep) { asleep = false; check(); }
  }, { passive: true });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") check(); else clearTimeout(timer); });
  // A script on this page just saved something that changes other parts of it (finishing a session ticks the
  // Getting started card): look right away instead of at the next poll.
  document.addEventListener("pomodoro:saved", () => { lastInput = Date.now(); check(); });

  async function changed(remote) {
    document.dispatchEvent(new CustomEvent("pomodoro:remote", { detail: { remote } }));
    const swapped = await refresh();
    if (remote && swapped && Date.now() - lastInput > 4000) UI.toast("Updated just now");   // not right after your own click
  }

  // ---------- refresh: fetch this page again, swap in what changed ----------

  async function refresh() {
    const main = document.getElementById("main");
    if (!main || !main.hasAttribute("data-live")) return false;
    busy = true;
    try {
      const res = await fetch(location.pathname + location.search, { credentials: "same-origin", headers: { "X-Requested-With": "live" } });
      if (!res.ok || res.redirected) return false;
      const doc = new DOMParser().parseFromString(await res.text(), "text/html");
      const next = doc.getElementById("main");
      if (!next) return false;
      // Same form token as the page we have (both are valid), so it doesn't count as a change.
      for (const i of next.querySelectorAll('input[name="csrf_token"]')) i.setAttribute("value", CSRF);
      UI.style(next);
      const v = doc.querySelector('meta[name="data-version"]');
      if (v) { known = Math.max(known, Number(v.content) || 0); meta.content = String(known); }
      const changedNodes = [];
      morph(main, next, 0, changedNodes);
      for (const n of changedNodes) flash(n);
      return changedNodes.length > 0;
    } catch { return false; }
    finally { busy = false; }
  }

  const typing = () => {
    const a = document.activeElement;
    return a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) ? a : null;
  };
  const dirty = (node) => node.nodeType === 1 && (node.matches("form[data-dirty]") || !!node.querySelector("form[data-dirty]"));

  function morph(a, b, depth, out) {
    if (a.nodeType === 3 && b.nodeType === 3) {
      if (a.data !== b.data) { a.data = b.data; out.push(a.parentElement); }
      return;
    }
    if (a.nodeType !== b.nodeType || a.nodeType !== 1 || a.tagName !== b.tagName) { swap(a, b, out); return; }
    if (a.hasAttribute("data-live-skip")) return;
    if (a.tagName === "DETAILS") { if (a.open) b.setAttribute("open", ""); else b.removeAttribute("open"); }
    if (a.isEqualNode(b)) return;
    const focus = typing();
    if (dirty(a) || (focus && a === focus)) return;
    const ac = [...a.childNodes], bc = [...b.childNodes];
    if (ac.length !== bc.length || depth > 12) {
      if (focus && a.contains(focus)) return;           // don't pull the field out from under the cursor
      swap(a, b, out); return;
    }
    syncAttrs(a, b, out);
    for (let i = 0; i < ac.length; i++) morph(ac[i], bc[i], depth + 1, out);
  }

  function syncAttrs(a, b, out) {
    let diff = false;
    for (const { name, value } of [...b.attributes]) {
      if (name === "style" || name === "open") continue;
      if (a.getAttribute(name) !== value) { a.setAttribute(name, value); diff = true; }
    }
    for (const { name } of [...a.attributes]) {
      if (name === "style" || name === "open" || name === "hidden" && a.hasAttribute("data-dismiss")) continue;
      if (!b.hasAttribute(name)) { a.removeAttribute(name); diff = true; }
    }
    if (diff) out.push(a);
  }

  function swap(a, b, out) {
    if (a.nodeType === 1 && b.nodeType === 1) {
      const open = new Set([...a.querySelectorAll("details[data-key][open]")].map((d) => d.dataset.key));
      for (const d of b.querySelectorAll("details[data-key]")) d.open = open.has(d.dataset.key);
    }
    const node = document.adoptNode(b);
    a.replaceWith(node);
    if (node.nodeType === 1) { UI.bind(node); out.push(node); }
    else if (node.parentElement) out.push(node.parentElement);
  }

  function flash(node) {
    const el = node && node.closest ? (node.closest("li, .req, .topic, .term, .chain-row, .card, .start, p, h1, h2") || node) : null;
    if (!el || el.id === "main") return;
    el.classList.remove("live-flash"); void el.offsetWidth; el.classList.add("live-flash");
    setTimeout(() => el.classList.remove("live-flash"), 1800);
  }

  // ---------- one-click forms ----------

  document.addEventListener("submit", async (e) => {
    const form = e.target;
    if (!(form instanceof HTMLFormElement) || !form.hasAttribute("data-quick")) return;
    e.preventDefault();
    const body = new FormData(form, e.submitter || undefined);
    form.classList.add("is-sending");
    try {
      const res = await fetch(form.action, {
        method: "POST", body, credentials: "same-origin", headers: { "X-Requested-With": "fetch", "X-CSRFToken": CSRF },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) { UI.toast(data.error || "That didn't work. Reload the page and try again.", "error"); return; }
      if (typeof data.version === "number") known = data.version;
      const swapped = await refresh();
      if (!swapped) location.reload();
      const undo = data.undo && Object.keys(data.undo).length ? () => quickPost(form.action, data.undo) : null;
      UI.toast(data.message || "Saved", "", undo ? { label: "Undo", run: undo } : null);
    } catch {
      form.submit();                                  // no network for fetch? fall back to a normal post
    } finally {
      form.classList.remove("is-sending");
    }
  });

  // Undo: the same endpoint with the values from before.
  async function quickPost(action, fields) {
    const body = new FormData();
    for (const [k, v] of Object.entries(fields)) body.append(k, v);
    try {
      const res = await fetch(action, { method: "POST", body, credentials: "same-origin",
                                        headers: { "X-Requested-With": "fetch", "X-CSRFToken": CSRF } });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) { UI.toast(data.error || "Couldn't undo that.", "error"); return; }
      if (typeof data.version === "number") known = data.version;
      await refresh();
      UI.toast("Undone");
    } catch { UI.toast("Couldn't undo that.", "error"); }
  }

  // ---------- forms with unsaved input ----------
  // Live refresh leaves them alone; edit pages also ask before you leave with unsaved changes.

  document.addEventListener("input", (e) => {
    const f = e.target.form;
    if (f && !f.hasAttribute("data-quick") && f.method.toLowerCase() === "post") f.setAttribute("data-dirty", "");
  });
  document.addEventListener("submit", (e) => { if (e.target instanceof HTMLFormElement) e.target.removeAttribute("data-dirty"); }, true);
  addEventListener("beforeunload", (e) => {
    if (document.querySelector("form[data-dirty-guard][data-dirty]")) { e.preventDefault(); e.returnValue = ""; }
  });

  schedule();
})();
