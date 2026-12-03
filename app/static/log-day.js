// Click a bar in the focus-per-day chart to see that day's focus broken down by course/project.
"use strict";
(() => {
  const chart = document.getElementById("focus-chart"), panel = document.getElementById("day-detail");
  if (!chart || !panel) return;
  let openDate = null;

  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const mins = (n) => `${n} min`;
  const dmy = (iso) => { const [y, m, d] = iso.split("-"); return `${d}.${m}.${y}`; };

  function close() {
    panel.hidden = true; panel.replaceChildren(); openDate = null;
    chart.querySelectorAll(".col.sel").forEach((c) => c.classList.remove("sel"));
  }

  async function open(btn) {
    const date = btn.dataset.date;
    if (date === openDate) { close(); return; }        // click the same bar again to close
    chart.querySelectorAll(".col.sel").forEach((c) => c.classList.remove("sel"));
    btn.classList.add("sel");
    openDate = date;
    panel.hidden = false;
    panel.replaceChildren(el("p", "day-loading", "Loading…"));
    let data;
    try {
      const res = await fetch("/api/day-focus?date=" + encodeURIComponent(date), { credentials: "same-origin" });
      data = await res.json();
      if (!res.ok) throw new Error();
    } catch { panel.replaceChildren(el("p", "day-loading", "Couldn't load that day.")); return; }

    const head = el("div", "day-head");
    head.append(el("h3", null, dmy(date)), el("span", "day-total", data.total ? `${mins(data.total)} focused` : "No focus recorded"));
    const x = el("button", "day-close", "Close"); x.type = "button"; x.addEventListener("click", close);
    head.append(x);
    const frag = document.createDocumentFragment();
    frag.append(head);

    if (!data.groups.length) {
      frag.append(el("p", "day-empty", "Nothing tracked on this day."));
    } else {
      for (const g of data.groups) {
        const row = el("div", "day-group");
        const dot = el("i", "dot"); dot.setAttribute("aria-hidden", "true"); if (g.color) dot.style.setProperty("--c", g.color);
        const name = el("span", "day-ctx"); name.append(dot, document.createTextNode(g.context));
        row.append(name, el("span", "day-min", mins(g.minutes)));
        const sub = el("ul", "day-sessions");
        for (const s of g.sessions) {
          const li = el("li");
          li.append(el("span", "day-stitle", s.title), el("span", "day-smin", mins(s.minutes)));
          sub.append(li);
        }
        row.append(sub);
        frag.append(row);
      }
    }
    panel.replaceChildren(frag);
    panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  chart.addEventListener("click", (e) => { const btn = e.target.closest(".col[data-date]"); if (btn) open(btn); });
})();
