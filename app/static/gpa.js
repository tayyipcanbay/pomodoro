// GPA scenario calculator on the Study page. Seeded with the user's graded + remaining courses
// (from #gpa-data). Works out the average still needed on the remaining credits to hit a target,
// and projects a final grade from any "what-if" grades the user types. Respects the grade scale:
// German (de_1_5) is lower-is-better, others higher-is-better.
"use strict";
(() => {
  const dataEl = document.getElementById("gpa-data"), body = document.getElementById("gpa-body");
  if (!dataEl || !body) return;
  let data;
  try { data = JSON.parse(dataEl.textContent); } catch { return; }

  const b = data.bounds;                                  // null for a custom scale
  const lowerBetter = b ? b.lower_better : false;
  const step = b ? b.step : 0.1;
  const remCP = data.remaining.reduce((n, c) => n + c.credits, 0);
  const totalCP = data.graded_credits + remCP;
  const fmt = (x, d = 2) => (Number.isFinite(x) ? x.toFixed(d) : "—");
  const trunc1 = (x) => Math.floor(x * 10) / 10;          // German final grade truncates to 1 decimal

  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  // ---- current standing ----
  const now = el("p", "gpa-now");
  if (data.current == null) now.textContent = "No graded courses yet — enter a target and some what-if grades below.";
  else now.textContent = `So far: average ${fmt(data.current)} over ${fmt(data.graded_credits, 0)} graded credits.`;
  body.append(now);

  // ---- target + remaining ----
  const row = el("div", "gpa-row");
  const tLab = el("label", null, "Target GPA ");
  const target = el("input"); target.type = "number"; target.step = String(step); target.id = "gpa-target";
  target.inputMode = "decimal";
  if (data.target != null) target.value = data.target;
  else target.placeholder = lowerBetter ? "e.g. 2.5" : "e.g. 3.5";
  tLab.append(target);
  row.append(tLab, el("span", "gpa-rem", `Remaining: ${fmt(remCP, 0)} CP across ${data.remaining.length} course${data.remaining.length === 1 ? "" : "s"}.`));
  body.append(row);

  const verdict = el("p", "gpa-verdict"); verdict.id = "gpa-verdict"; body.append(verdict);

  // ---- what-if per-course grades ----
  const inputs = [];
  if (data.remaining.length) {
    const wrap = el("details", "gpa-what");
    wrap.append(el("summary", null, "Try specific grades (what-if)"));
    const tbl = el("div", "gpa-grid");
    for (const c of data.remaining) {
      const nm = el("span", "gpa-cname"); nm.textContent = c.name;
      const cp = el("span", "gpa-ccp", `${fmt(c.credits, 0)} CP`);
      const inp = el("input"); inp.type = "number"; inp.step = String(step); inp.inputMode = "decimal";
      inp.className = "gpa-cgrade"; inp.dataset.cp = String(c.credits);
      inp.setAttribute("aria-label", "Grade for " + c.name);
      inputs.push(inp);
      tbl.append(nm, cp, inp);
    }
    wrap.append(tbl);
    const proj = el("p", "gpa-proj"); proj.id = "gpa-proj"; wrap.append(proj);
    body.append(wrap);
  }

  function recompute() {
    const T = parseFloat(target.value);
    const haveT = Number.isFinite(T);
    const v = document.getElementById("gpa-verdict");
    const proj = document.getElementById("gpa-proj");

    if (!remCP) { v.textContent = data.current == null ? "Add courses with credits to use this." : `All graded — your GPA is ${fmt(data.current)}.`; if (proj) proj.textContent = ""; return; }
    if (!haveT) { v.textContent = "Enter a target to see the average you need."; if (proj) proj.textContent = ""; return; }

    const required = (T * totalCP - data.graded_points) / remCP;   // avg needed on remaining CP
    const dir = lowerBetter ? "at or below" : "at or above";
    let msg = `To finish ${dir} ${fmt(T)}, you need to average ${fmt(required)} across the remaining ${fmt(remCP, 0)} CP.`;
    if (b) {
      const impossible = lowerBetter ? required < b.best : required > b.best;
      const comfortable = lowerBetter ? required >= b.pass : required <= b.pass;
      if (impossible) msg = `Out of reach — even a perfect ${fmt(b.best)} average on the remaining ${fmt(remCP, 0)} CP won't reach ${fmt(T)}.`;
      else if (comfortable) msg = `Comfortable — just passing the remaining ${fmt(remCP, 0)} CP reaches ${fmt(T)} (needed average ${fmt(required)}).`;
    }
    v.textContent = msg;

    if (proj) {
      let pts = data.graded_points, used = data.graded_credits;
      for (const inp of inputs) {
        const g = parseFloat(inp.value), cp = parseFloat(inp.dataset.cp);
        if (Number.isFinite(g)) { pts += g * cp; used += cp; }
        else { pts += required * cp; used += cp; }   // unfilled courses assume the required average
      }
      const f = pts / used;
      const anyFilled = inputs.some((i) => Number.isFinite(parseFloat(i.value)));
      let line = `Projected final: ${fmt(f)}`;
      if (data.scale === "de_1_5") line += ` (counts as ${fmt(trunc1(f), 1)})`;
      if (!anyFilled) line += " — fill grades above to see the effect; blanks assume the needed average.";
      proj.textContent = line;
    }
  }

  target.addEventListener("input", recompute);
  inputs.forEach((i) => i.addEventListener("input", recompute));
  recompute();
})();
