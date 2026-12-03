// Note editor: Write / Preview tabs, ⌘S / Ctrl+S to save, a warning before leaving with unsaved text.
(() => {
  const form = document.getElementById("editor");
  if (!form) return;
  const body = document.getElementById("body");
  const write = document.getElementById("write");
  const preview = document.getElementById("preview");
  const tWrite = document.getElementById("tab-write");
  const tPreview = document.getElementById("tab-preview");
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  let dirty = false;

  form.addEventListener("input", () => { dirty = true; });
  form.addEventListener("submit", (e) => {
    dirty = false;
    // Saving draws new figures before the page comes back; say so instead of looking stuck.
    const figures = (body.value.match(/^\s*```tikz\b/gm) || []).length;
    const btn = e.submitter || form.querySelector('button[type="submit"]');
    if (figures && btn) {
      btn.textContent = `Saving, drawing ${figures} figure${figures === 1 ? "" : "s"}…`;
      setTimeout(() => { btn.disabled = true; }, 0);       // after the browser has read the button's name/value
    }
  });
  window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });

  function show(which) {
    const p = which === "preview";
    write.hidden = p; preview.hidden = !p;
    tWrite.setAttribute("aria-selected", String(!p));
    tPreview.setAttribute("aria-selected", String(p));
    if (!p) body.focus();
  }

  let ticking = null;
  async function renderPreview() {
    // New figures are drawn by TeX on the server and can take 10–20 s the first time, so say how many and count
    // the seconds; figures drawn before come from the cache at once.
    const figures = (body.value.match(/^\s*```tikz\b/gm) || []).length;
    const msg = Object.assign(document.createElement("p"), { className: "meta" });
    msg.setAttribute("role", "status");
    const started = Date.now();
    const say = () => {
      const s = Math.round((Date.now() - started) / 1000);
      msg.textContent = figures
        ? `Drawing ${figures} figure${figures === 1 ? "" : "s"}… ${s} s. New figures take a few seconds each; ones you've drawn before appear at once.`
        : "Rendering…";
    };
    say();
    clearInterval(ticking);
    if (figures) ticking = setInterval(say, 1000);
    preview.replaceChildren(msg);
    show("preview");
    try {
      const r = await fetch("/api/notes/preview", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify({ body: body.value }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || "Preview failed");
      // The server sanitizes this HTML with an allow-list before sending it.
      preview.innerHTML = data.html || '<p class="meta">Nothing written yet.</p>';
      // Figure problems (limit reached, renderer down, TeX errors) above the preview, as plain text.
      const problems = (data.figures && data.figures.problems) || [];
      if (problems.length) {
        const box = Object.assign(document.createElement("div"), { className: "figure-notes" });
        box.setAttribute("role", "status");
        for (const p of problems) box.append(Object.assign(document.createElement("p"), { textContent: p }));
        preview.prepend(box);
      }
    } catch (err) {
      preview.replaceChildren(Object.assign(document.createElement("p"), { className: "error", textContent: "Couldn't show the preview. Your text is safe; try again." }));
    } finally {
      clearInterval(ticking);
    }
  }

  tWrite.addEventListener("click", () => show("write"));
  tPreview.addEventListener("click", renderPreview);
  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      dirty = false;
      form.requestSubmit();
    }
  });
})();
