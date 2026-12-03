// Select any text in a note → a "Quote in Claude" button appears. It copies the quote plus a
// unique reference to this note (id + title), so you can paste it into Claude and ask about it.
// Claude resolves the full context from the id with get_note over the Pomodoro connector.
"use strict";
(() => {
  const prose = document.getElementById("noteprose");
  const btn = document.getElementById("quotebtn");
  const toast = document.getElementById("quotetoast");
  if (!prose || !btn) return;
  const id = prose.dataset.noteId, title = prose.dataset.noteTitle || "this note";
  let text = "";

  // The current selection, but only if it lies inside the note body.
  function selectionInProse() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
    const r = sel.getRangeAt(0);
    if (!prose.contains(r.commonAncestorContainer)) return null;
    const s = sel.toString().trim();
    return s ? { s, rect: r.getBoundingClientRect() } : null;
  }

  function place() {
    const hit = selectionInProse();
    if (!hit) { btn.hidden = true; return; }
    const quote = hit.s.split("\n").map((l) => "> " + l.trim()).join("\n");
    text = `From my Pomodoro note "${title}" (id: ${id}):\n\n${quote}\n`;
    // Float the button just above the selection, kept inside the viewport.
    const x = Math.min(Math.max(8, hit.rect.left), window.innerWidth - 150);
    const y = hit.rect.top - 42;
    btn.style.left = x + "px";
    btn.style.top = (y < 8 ? hit.rect.bottom + 8 : y) + "px";
    btn.hidden = false;
  }

  async function copy() {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(text);
      else {
        const ta = document.createElement("textarea");
        ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
        document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
      }
      if (toast) { toast.hidden = false; setTimeout(() => { toast.hidden = true; }, 1800); }
    } catch { /* clipboard blocked; nothing to do */ }
  }

  document.addEventListener("selectionchange", place);
  // mousedown on the button fires before the selection clears, so use it instead of click.
  btn.addEventListener("mousedown", (e) => { e.preventDefault(); copy(); btn.hidden = true; });
  window.addEventListener("scroll", () => { if (!btn.hidden) place(); }, { passive: true });
})();
