// The running timer on every page: a small clock in the header and a thin progress line under it.
// It reads what the Today page saved on this device, so it costs no server requests.
"use strict";
(() => {
  const mini = document.getElementById("mini"), bar = document.getElementById("hprogress");
  if (!mini || !bar) return;
  const onToday = document.body.classList.contains("page-today");
  const qpill = document.getElementById("qpill");
  const fill = bar.firstElementChild, label = mini.querySelector(".mini-phase"), clock = mini.querySelector(".mini-clock"),
        soundBtn = document.getElementById("mini-sound");
  const S = window.PomodoroSound;
  const baseTitle = document.title;
  const NAMES = { focus: "Focus", break: "Break", long_break: "Long break" };
  const fmt = (ms) => { const x = Math.max(0, Math.ceil(ms / 1000)); return String(Math.floor(x / 60)).padStart(2, "0") + ":" + String(x % 60).padStart(2, "0"); };
  const fmtUp = (ms) => { const x = Math.max(0, Math.floor(ms / 1000)), h = Math.floor(x / 3600), p = (n) => String(n).padStart(2, "0"); return (h ? h + ":" : "") + p(Math.floor((x % 3600) / 60)) + ":" + p(x % 60); };

  function state() {
    try { return (JSON.parse(localStorage.getItem("pomodoro:v2") || "{}").display) || null; } catch { return null; }
  }

  // The tab's icon shows the running timer: a ring that fills up (tomato for focus, sage for breaks).
  const icon = document.querySelector('link[rel="icon"]'), plainIcon = icon ? icon.href : "";
  let iconKey = "";
  function tabIcon(frac, phase) {
    if (!icon) return;
    const key = frac == null ? "" : `${phase}:${Math.round(frac * 40)}`;
    if (key === iconKey) return;
    iconKey = key;
    if (frac == null) { icon.href = plainIcon; icon.type = "image/svg+xml"; return; }
    const c = document.createElement("canvas"); c.width = c.height = 64;
    const g = c.getContext("2d"), css = getComputedStyle(document.documentElement);
    const col = (phase === "focus" ? css.getPropertyValue("--tomato") : css.getPropertyValue("--sage")).trim() || "#cf3a28";
    g.lineWidth = 9; g.lineCap = "round";
    g.strokeStyle = "rgba(128,128,128,.28)"; g.beginPath(); g.arc(32, 32, 25, 0, Math.PI * 2); g.stroke();
    g.strokeStyle = col; g.beginPath(); g.arc(32, 32, 25, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * Math.max(0.02, frac)); g.stroke();
    icon.type = "image/png"; icon.href = c.toDataURL("image/png");
  }

  function draw() {
    const d = state();
    const idle = () => { mini.hidden = true; bar.hidden = true; document.title = baseTitle; if (qpill) qpill.hidden = onToday; tabIcon(null); };
    if (!d || d.phase === "over") { idle(); if (!onToday) S && S.ambience(false); return; }
    if (d.up) {                                  // open-ended session: count up, no progress bar
      const e = (d.elapsed || 0) + (d.running && d.segStart ? Date.now() - d.segStart : 0);
      if (!d.running && e <= 0) { idle(); return; }
      if (qpill) qpill.hidden = true;
      bar.hidden = true; tabIcon(null);
      if (onToday) { if (S) S.ambience(d.running); return; }
      mini.hidden = false;
      mini.dataset.phase = "focus";
      mini.dataset.state = d.running ? "running" : "paused";
      label.textContent = d.running ? "Focus" : "Paused";
      clock.textContent = fmtUp(e);
      mini.title = `Open-ended focus: ${d.title}`;
      document.title = `${fmtUp(e)} ${d.running ? "" : "paused "}· ${baseTitle}`;
      if (S) { S.ambience(d.running); if (soundBtn) soundBtn.hidden = !S.waiting(); }
      return;
    }
    // "Keep adding 5 min" is on and the Today page isn't open to do it: extend here too, ringing once each time.
    let endsAt = d.endsAt, total = d.total;
    if (d.running && d.extend && Date.now() >= endsAt) {
      const k = Math.floor((Date.now() - endsAt) / 300000) + 1, crossed = endsAt + (k - 1) * 300000;
      endsAt += k * 300000; total += k * 300000;
      if (S && !onToday && localStorage.getItem("pomodoro:rang") !== String(crossed)) { localStorage.setItem("pomodoro:rang", String(crossed)); S.cue("end"); }
    }
    const left = d.running ? endsAt - Date.now() : d.left;
    const started = d.running || d.left < total;
    if (!started) { idle(); return; }
    if (qpill) qpill.hidden = true;
    const done = d.running && left <= 0;
    bar.hidden = false;
    bar.dataset.phase = d.phase;
    fill.style.transform = `scaleX(${Math.min(1, Math.max(0, 1 - left / total)).toFixed(4)})`;
    tabIcon(Math.min(1, Math.max(0, 1 - left / total)), d.phase);
    if (onToday) return;                         // Today shows the big clock itself
    mini.hidden = false;
    mini.dataset.phase = d.phase;
    mini.dataset.state = done ? "done" : d.running ? "running" : "paused";
    label.textContent = done ? (d.phase === "focus" ? "Focus done" : "Break over") : d.running ? NAMES[d.phase] : "Paused";
    clock.textContent = done ? "" : fmt(left);
    mini.title = done ? "Open the timer to go on" : `${NAMES[d.phase]}, round ${d.round} of ${d.rounds}: ${d.title}`;
    document.title = done ? `Time's up · ${baseTitle}` : `${fmt(left)} ${d.running ? "" : "paused "}· ${baseTitle}`;
    if (S) {
      S.ambience(d.running && !done && d.phase === "focus");
      if (done) {
        const key = "pomodoro:rang";
        if (localStorage.getItem(key) !== String(d.endsAt)) { localStorage.setItem(key, String(d.endsAt)); S.cue(d.kind || "end"); }
      }
      if (soundBtn) soundBtn.hidden = !S.waiting();
    }
  }

  if (soundBtn) soundBtn.addEventListener("click", (e) => { e.preventDefault(); S.unlock(); });
  if (S) S.onChange(() => { if (soundBtn) soundBtn.hidden = !S.waiting(); });
  window.addEventListener("storage", (e) => { if (e.key === "pomodoro:v2") draw(); });
  document.addEventListener("pomodoro:changed", draw);
  setInterval(draw, 1000);
  draw();
})();
