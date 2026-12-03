// Small page helpers. Inline styles are blocked by our CSP, so sizes and colours come from data attributes.
// style(root) only turns data attributes into styles (safe to run on a page fetched in the background);
// bind(root) adds behaviour (copy buttons, "Hide" links). live.js runs both on parts it swaps in.
"use strict";
window.PomodoroUI = (() => {
  const HEX = /^#[0-9a-fA-F]{6}$/;

  function style(root) {
    for (const el of root.querySelectorAll("[data-w]")) {
      el.style.width = Math.max(0, Math.min(100, parseFloat(el.dataset.w) || 0)) + "%";
    }
    for (const el of root.querySelectorAll("[data-h]")) {
      el.style.height = Math.max(0, Math.min(100, parseFloat(el.dataset.h) || 0)) + "%";
    }
    // Course and project colours: --c on the element, used by .dot, .sw and friends.
    for (const el of root.querySelectorAll("[data-c]")) {
      if (HEX.test(el.dataset.c)) el.style.setProperty("--c", el.dataset.c);
    }
    // "Hide" links for hints: remembered on this device.
    for (const box of root.querySelectorAll("[data-dismiss]")) {
      try { if (localStorage.getItem("pomodoro:hide:" + box.dataset.dismiss)) box.hidden = true; } catch { /* private mode */ }
    }
  }

  function bind(root) {
    // Copy buttons: <button data-copy="#id"> copies that element's text (or a field's value).
    for (const btn of root.querySelectorAll("[data-copy]")) {
      btn.addEventListener("click", async () => {
        const src = document.querySelector(btn.dataset.copy);
        if (!src) return;
        const text = "value" in src && src.value !== undefined ? src.value : src.textContent;
        const label = btn.textContent;
        try { await navigator.clipboard.writeText(text.trim()); btn.textContent = "Copied"; }
        catch { if (src.select) src.select(); btn.textContent = "Press ⌘C to copy"; }
        setTimeout(() => { btn.textContent = label; }, 1800);
      });
    }
    for (const box of root.querySelectorAll("[data-dismiss]")) {
      const btn = box.querySelector("[data-dismiss-button]");
      if (btn) btn.addEventListener("click", () => {
        box.hidden = true;
        try { localStorage.setItem("pomodoro:hide:" + box.dataset.dismiss, "1"); } catch { /* fine */ }
      });
    }
  }

  // Toasts: one short line at the bottom, gone after a moment.
  let toastTimer = null;
  // action: {label, run} adds a button (e.g. Undo) and keeps the toast up a little longer.
  function toast(text, kind = "", action = null) {
    const t = document.getElementById("toast");
    if (!t) return;
    t.replaceChildren(document.createTextNode(text));
    if (action) {
      const b = document.createElement("button"); b.type = "button"; b.textContent = action.label;
      b.addEventListener("click", () => { hide(); action.run(); });
      t.append(b);
    }
    t.classList.toggle("has-action", !!action);
    t.dataset.kind = kind; t.hidden = false;
    t.classList.remove("show"); void t.offsetWidth; t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(hide, kind === "error" ? 5000 : action ? 6000 : 2200);
  }
  function hide() {
    const t = document.getElementById("toast");
    clearTimeout(toastTimer);
    if (!t) return;
    t.classList.remove("show"); setTimeout(() => { if (!t.classList.contains("show")) t.hidden = true; }, 300);
  }

  // "/" opens search from anywhere (unless you're typing).
  document.addEventListener("keydown", (e) => {
    if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
    const a = document.activeElement;
    if (a && (/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || a.isContentEditable)) return;
    const link = document.getElementById("searchlink");
    if (link) { e.preventDefault(); location.href = link.href; }
  });

  style(document); bind(document);
  return { style, bind, toast };
})();
