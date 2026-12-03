// Today: run pomodoro rounds for today's sessions.
// Every continuous stretch of focus or break is sent to the server as an "interval",
// so the log shows real minutes. Server text is always inserted with textContent.
"use strict";
{
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const CSRF = document.querySelector('meta[name="csrf-token"]').content;
const LS = "pomodoro:v2";
const store = {
  get() { try { return JSON.parse(localStorage.getItem(LS) || "{}"); } catch { return {}; } },
  set(v) { try { localStorage.setItem(LS, JSON.stringify(v)); } catch { /* private mode */ } },
};
const calm = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

let sessions = [], curId = null, t = null, chime = [], notesTimer = null, notesFor = null, today = "";
let seen = null, justDone = null;            // session ids already shown (to mark new arrivals); the goal just ticked
const Sound = window.PomodoroSound;
let writes = Promise.resolve();
const saved = store.get();
saved.timers = saved.timers || {};
let quickLen = [15, 25, 30, 45, 50, 60, 90].includes(saved.quickLen) ? saved.quickLen : 25;
let quickOpen = !!saved.quickOpen;             // quick-start an open-ended (count-up) session
$("auto").checked = !!saved.auto;
$("extend").checked = !!saved.extend;          // focus ran out: add 5 min instead of ending the round
const EXTRA = 5 * 60000;
$("qlen").value = quickOpen ? "open" : String(quickLen);

const cur = () => sessions.find((s) => s.id === curId);
const dur = (phase, s) => (phase === "focus" ? s.focus_min : phase === "long_break" ? s.long_break_min : s.break_min) * 60000;
// Length of the stretch running now: its planned length plus any +5s (t.full is set once extended).
const full = (s) => (t && t.full) || dur(t.phase, s);
const fmt = (ms) => { const x = Math.max(0, Math.ceil(ms / 1000)); return String(Math.floor(x / 60)).padStart(2, "0") + ":" + String(x % 60).padStart(2, "0"); };
// count-up clock for open-ended sessions: m:ss, or h:mm:ss past an hour.
const fmtUp = (ms) => { const x = Math.max(0, Math.floor(ms / 1000)), h = Math.floor(x / 3600), p = (n) => String(n).padStart(2, "0"); return (h ? h + ":" : "") + p(Math.floor((x % 3600) / 60)) + ":" + p(x % 60); };
// live elapsed of an open-ended timer: banked time plus the running stretch.
const upElapsed = (tm) => (tm.elapsed || 0) + (tm.running && tm.segStart ? Date.now() - tm.segStart : 0);
const status = (m) => { $("status").textContent = m || ""; };
const isOpen = (s) => s.status === "planned" || s.status === "active";

// Which sound ends the stretch that is running now.
function chimeKind() {
  const s = cur();
  if (!s || !t) return "end";
  if (t.phase !== "focus") return "breakEnd";
  if ($("extend").checked) return "end";        // it'll keep going, so not the "all done" fanfare
  return t.round >= s.rounds ? "complete" : "end";
}

function persist() {
  if (t && curId) saved.timers[curId] = t;
  for (const id of Object.keys(saved.timers)) if (!sessions.some((s) => s.id === id)) delete saved.timers[id];
  saved.curId = curId; saved.auto = $("auto").checked; saved.extend = $("extend").checked; saved.quickLen = quickLen; saved.quickOpen = quickOpen;
  // What the small header timer on other pages shows.
  const s = cur();
  saved.display = s && t && t.phase !== "over" && s.status !== "done" ? {
    sid: s.id, title: shortTitle(s), phase: t.phase, round: t.round, rounds: s.rounds, running: t.running,
    endsAt: t.endsAt, left: t.left, total: full(s), kind: chimeKind(), color: s.color || "",
    extend: t.phase === "focus" && $("extend").checked,
    up: !!t.up, elapsed: t.elapsed || 0, segStart: t.segStart || 0,
  } : null;
  store.set(saved);
  document.dispatchEvent(new Event("pomodoro:changed"));
}

// ---------- server ----------

async function api(method, path, body) {
  const opts = { method, credentials: "same-origin", headers: { "X-CSRFToken": CSRF } };
  if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const res = await fetch(path, opts);
  if (res.status === 401) { location.href = "/login?next=/"; throw new Error("Please sign in again."); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || ("Request failed (" + res.status + ")"));
  return data;
}

// Writes run one after another; the session they return replaces our copy.
function write(method, path, body) {
  const p = writes.then(() => api(method, path, body)).then((data) => {
    if (data && data.id && data.goals) replaceSession(data);
    status("Saved"); return data;
  }, (e) => { status("Not saved: " + e.message); return null; });
  writes = p;
  return p;
}

function replaceSession(data) {
  const i = sessions.findIndex((s) => s.id === data.id);
  if (i >= 0) sessions[i] = data; else sessions.push(data);
  if (seen) seen.add(data.id);                 // our own new session isn't "new from elsewhere"
  render();
}

let loading = null;
function load() {
  if (!loading) loading = doLoad().finally(() => { loading = null; });
  return loading;
}
async function doLoad() {
  await writes;
  let data;
  try { data = await api("GET", "/api/today"); }
  catch (e) { status(e instanceof TypeError ? "Can't reach the server. It may be waking up, try again in a moment." : e.message); return; }
  today = data.today;
  sessions = data.sessions || [];
  if (!cur()) {
    const want = sessions.find((s) => s.id === saved.curId);
    const first = want || sessions.find((s) => s.status === "active") || sessions.find((s) => s.status === "planned");
    curId = first ? first.id : null; t = null;
  }
  if (cur() && !t) t = saved.timers[curId] || fresh(cur());
  persist(); render();
  if (!seen) seen = new Set(sessions.map((s) => s.id));
  maybeSetTimezone(data.timezone);
}

function maybeSetTimezone(serverTz) {
  const local = Intl.DateTimeFormat().resolvedOptions().timeZone;
  if (!local || local === serverTz || saved.tzSent === local) return;
  saved.tzSent = local; store.set(saved);
  api("PATCH", "/api/me", { timezone: local }).then(() => load(), () => {});
}

// ---------- timer ----------

function fresh(s) {
  if (s.open_ended) {
    return { phase: s.status === "done" ? "over" : "focus", up: true, elapsed: 0, round: 1, running: false, endsAt: 0, left: 0, segStart: null };
  }
  const over = s.rounds_done >= s.rounds || s.status === "done";
  return { phase: over ? "over" : "focus", round: Math.min(s.rounds, s.rounds_done + 1), running: false, endsAt: 0, left: dur("focus", s), segStart: null };
}

function select(id) {
  if (id === curId) return;
  if (t && t.running) { status("Pause the timer before switching sessions."); return; }
  flushNotes();
  curId = id; t = saved.timers[id] || fresh(cur());
  persist(); render();
}

function unlockAudio() { if (Sound) Sound.unlock(); }
// The end sound is scheduled on the audio clock, so it rings on time even in a background tab.
function scheduleChime(ms) {
  cancelChime();
  if (Sound) chime = Sound.cue(chimeKind(), ms);
  try { localStorage.setItem("pomodoro:rang", String(t.endsAt)); } catch { /* fine */ }   // the header timer won't ring twice
}
function cancelChime() { for (const o of chime) { try { o.stop(); } catch { /* done */ } } chime = []; }

// Send the stretch that just ended (if it lasted at least a few seconds).
function recordStretch(endMs, completed) {
  const s = cur();
  if (!s || !t || !t.segStart) return;
  const start = new Date(t.segStart), end = new Date(endMs);
  t.segStart = null;
  if (end - start < 5000) return;
  write("POST", "/api/sessions/" + s.id + "/intervals",
    { kind: t.phase, started_at: start.toISOString(), ended_at: end.toISOString(), completed });
}

function startPause() {
  const s = cur();
  if (!s || !t || t.phase === "over" || s.status === "done") return;
  unlockAudio();
  if (t.running) {
    const n = Date.now();
    if (t.up && t.segStart) t.elapsed = (t.elapsed || 0) + (n - t.segStart);   // bank the stretch
    recordStretch(n, false);
    if (!t.up) t.left = t.endsAt - n;
    t.running = false; cancelChime();
    if (Sound) Sound.cue("pause");
  } else {
    const n = Date.now();
    t.running = true; t.segStart = n;
    if (!t.up) { t.endsAt = n + t.left; scheduleChime(t.left); }   // open-ended never expires, so no chime
    if (Sound) Sound.cue("start");
    pulse(true);
    if (s.status === "planned") write("PATCH", "/api/sessions/" + s.id, { status: "active" });
  }
  persist(); render();
}

// Start a focus session right away, without planning it first. Name and goals can come later.
async function quickStart() {
  if (t && t.running) { status("Pause the running timer first."); return; }
  unlockAudio();
  flushNotes();
  // One round of the length picked: "15 min" means 15 minutes, not 4 × 15 planned for the day. +5 min and
  // "Keep adding 5 min" stretch it; the plan and the log count what was picked.
  const made = await write("POST", "/api/sessions", quickOpen
    ? { title: "Quick focus", open_ended: true, focus_min: 25, break_min: 5, rounds: 1 }
    : { title: "Quick focus", focus_min: quickLen, break_min: quickLen >= 45 ? 10 : 5, rounds: 1 });
  if (!made) return;
  curId = made.id; t = fresh(made);
  persist();
  startPause();
  status("Started. Click the title to name it, and add goals below if you like.");
}

function advance(completed) {
  const s = cur();
  if (!s || !t || t.up) return;   // open-ended sessions never auto-advance
  const prevEnd = t.endsAt;
  if (t.phase === "focus") {
    if (completed && s.rounds_done < t.round) { s.rounds_done = t.round; write("PATCH", "/api/sessions/" + s.id, { rounds_done: t.round }); }
    if (t.round >= s.rounds) { Object.assign(t, { phase: "over", running: false, left: 0, segStart: null }); cancelChime(); persist(); render(); return; }
    t.phase = t.round % s.long_break_every === 0 ? "long_break" : "break";
  } else {
    t.round = Math.min(s.rounds, t.round + 1); t.phase = "focus";
  }
  t.left = dur(t.phase, s); t.full = 0; t.bonus = false;
  t.running = completed && $("auto").checked;
  if (t.running) { t.endsAt = prevEnd + t.left; t.segStart = prevEnd; scheduleChime(t.endsAt - Date.now()); }
  else cancelChime();
  persist(); render();
  if (completed) pulse(false);
}

setInterval(() => {
  if (!t || !t.running) return;
  if (t.up) { drawClock(); return; }   // count-up: just redraw, nothing to expire
  t.left = t.endsAt - Date.now();
  if (t.left <= 0) {
    if (t.phase === "focus" && $("extend").checked) autoExtend();
    else { recordStretch(t.endsAt, true); advance(true); }
  }
  else drawClock();
}, 250);

// +5 min: add five minutes to the stretch running now. After the last round it opens five extra minutes of focus.
function addFive() {
  const s = cur();
  if (!s || !t || t.up || s.status === "done") return;
  unlockAudio();
  if (t.phase === "over") {
    Object.assign(t, { phase: "focus", round: s.rounds, left: EXTRA, full: EXTRA, bonus: true, running: true, segStart: Date.now() });
    t.endsAt = t.segStart + EXTRA;
    if (Sound) Sound.cue("start");
  } else {
    t.full = full(s) + EXTRA; t.left += EXTRA;
    if (t.running) t.endsAt += EXTRA;
  }
  if (t.running) scheduleChime(t.endsAt - Date.now());
  persist(); render(); pulse(false);
  status("Added 5 minutes.");
}

// Focus ran out with "keep adding 5 min" on: the round counts as done, the clock keeps going.
// The same focus stretch carries on, so the log gets the real minutes when you finish or skip.
function autoExtend() {
  const s = cur();
  if (s.rounds_done < t.round) { s.rounds_done = t.round; write("PATCH", "/api/sessions/" + s.id, { rounds_done: t.round }); }
  const n = Date.now();
  while (t.endsAt <= n) { t.endsAt += EXTRA; t.full = full(s) + EXTRA; }   // catches up if the tab slept
  t.left = t.endsAt - n;
  scheduleChime(t.left);
  persist(); render(); pulse(false);
  status("Time's up, added 5 minutes. Press Finish session when you're done.");
}

async function finishOrReopen() {
  const s = cur();
  if (!s) return;
  if (s.status === "done") { write("PATCH", "/api/sessions/" + s.id, { status: "active" }); return; }
  unlockAudio();
  if (t && t.running) { recordStretch(Date.now(), false); t.running = false; cancelChime(); }
  clearTimeout(notesTimer); notesTimer = null;
  write("PATCH", "/api/sessions/" + s.id, { notes: $("notes").value });
  const done = await write("POST", "/api/sessions/" + s.id + "/finish");
  if (done) { celebrate(done); if (Sound) Sound.cue("finish"); document.dispatchEvent(new Event("pomodoro:saved")); }
  delete saved.timers[s.id];
  const next = sessions.find((x) => isOpen(x) && x.id !== s.id);
  curId = next ? next.id : s.id;
  t = next ? (saved.timers[next.id] || fresh(next)) : { ...fresh(cur()), phase: "over" };
  persist(); render();
}

function flushNotes() {
  if (!notesTimer) return;
  clearTimeout(notesTimer); notesTimer = null;
  const s = sessions.find((x) => x.id === notesFor);
  if (s && s.status !== "done") write("PATCH", "/api/sessions/" + s.id, { notes: $("notes").value });
}

// ---------- drawing ----------

function drawClock() {
  const s = cur();
  if (!s || !t) {
    $("clock").textContent = quickOpen ? "0:00" : fmt(quickLen * 60000); $("fill").style.width = "0%"; document.title = "Today · Pomodoro"; return;
  }
  const over = t.phase === "over";
  if (t.up) {                                   // open-ended: count up, no target bar
    const e = upElapsed(t);
    $("clock").textContent = over ? "Done" : fmtUp(e);
    $("fill").style.width = over ? "100%" : "0%";
    document.title = t.running ? fmtUp(e) + " · Focus" : "Today · Pomodoro";
    return;
  }
  // A running timer restored from storage still holds the time left when it was last saved (e.g. at the last
  // pause); work it out from endsAt so coming back to Today never flashes an old time.
  if (t.running && t.endsAt) t.left = Math.max(0, t.endsAt - Date.now());
  $("clock").textContent = over ? "Done" : fmt(t.left);
  $("fill").style.width = (over ? 100 : 100 * (1 - t.left / full(s))).toFixed(2) + "%";
  document.title = t.running ? fmt(t.left) + " · " + (t.phase === "focus" ? "Focus" : "Break") : "Today · Pomodoro";
}

const CHECK = '<svg viewBox="0 0 20 20"><path d="M4 10.5l4 4 8-9" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';

// "Numerical ODEs — Sheet 3" under a "Numerical ODEs" label reads twice; drop the repeated course name.
function shortTitle(x) {
  const c = x.context || "";
  if (c && x.title.toLowerCase().startsWith(c.toLowerCase())) {
    const rest = x.title.slice(c.length).replace(/^[\s\-–—:·,]+/, "");
    if (rest) return rest;
  }
  return x.title;
}
const mins = (n) => `${n} minute${n === 1 ? "" : "s"}`;
const colorDot = (c) => { const d = el("i", "dot"); if (c) d.style.setProperty("--c", c); d.setAttribute("aria-hidden", "true"); return d; };

// A short, quiet sign that the timer reacted. On start the band also takes a breath.
function pulse(big) {
  const c = $("clock");
  c.classList.remove("pulse"); void c.offsetWidth; c.classList.add("pulse");
  if (big && !calm()) { const n = $("now"); n.classList.remove("kick"); void n.offsetWidth; n.classList.add("kick"); }
}

// Finishing a session: a check draws itself and a few dots float up from the button. Skipped for reduced motion.
function celebrate(s) {
  if (calm()) return;
  const host = $("finish").parentElement, box = $("finish").getBoundingClientRect(), hb = host.getBoundingClientRect();
  const layer = el("div", "burst"); layer.setAttribute("aria-hidden", "true");
  layer.style.left = (box.left - hb.left + box.width / 2) + "px"; layer.style.top = (box.top - hb.top + box.height / 2) + "px";
  const hues = ["var(--tomato)", "var(--sage)", "var(--blue)", "var(--ochre)", "var(--ink)"];
  for (let i = 0; i < 16; i++) {
    const p = el("i"), a = (Math.PI * 2 * i) / 16 + Math.random() * 0.3, r = 46 + Math.random() * 46;
    p.style.setProperty("--x", Math.cos(a) * r + "px"); p.style.setProperty("--y", Math.sin(a) * r - 26 + "px");
    p.style.setProperty("--c", hues[i % hues.length]); p.style.animationDelay = (Math.random() * 90) + "ms";
    layer.append(p);
  }
  host.append(layer);
  setTimeout(() => layer.remove(), 1400);
  const note = el("p", "done-note", `Session done${s && s.focused_minutes ? `, ${mins(s.focused_minutes)} focused` : ""}. Nice work.`);
  note.setAttribute("role", "status");
  $("finish").after(note);
  setTimeout(() => note.remove(), 4200);
}

function render() {
  const s = cur(), has = !!s && !!t;
  if (Sound) Sound.ambience(!!(has && t.running && t.phase === "focus"));
  const quick = !has;
  $("now").dataset.phase = has && t.phase !== "over" ? t.phase : "focus";
  $("now").dataset.running = String(!!(has && t.running));
  $("now").dataset.mode = quick ? "quick" : "session";
  $("now").dataset.empty = String(!sessions.length);
  const locked = has && (t.phase === "over" || s.status === "done");
  $("start").disabled = locked;
  $("skip").disabled = !has || locked || !!(t && t.up); $("reset").disabled = !has || locked || !!(t && t.up);
  $("plus5").disabled = !has || s.status === "done" || !!(t && t.up);
  $("editlink").hidden = !s; $("rename").hidden = !s || s.status === "done";
  $("title").classList.toggle("renamable", !!s && s.status !== "done");
  if (s) $("editlink").href = `/plan/sessions/${s.id}/edit?next=/`;
  if (!has) {
    $("ctx").replaceChildren(document.createTextNode("Today"));
    $("title").textContent = sessions.some(isOpen) ? "Pick a session, or just start" : "Ready when you are";
    $("phase").textContent = quickOpen ? "Start an open-ended focus — counts up with no breaks until you finish." : `Start a ${quickLen}-minute focus right away. Name it and add goals while it runs.`;
    $("start").textContent = "Start focusing";
    $("tlabel").textContent = "focus";
  } else {
    const ctx = s.context || (s.planned_on !== today ? "From " + s.planned_on.slice(8, 10) + "." + s.planned_on.slice(5, 7) + "." : "Today");
    $("ctx").replaceChildren(...(s.context && s.color ? [colorDot(s.color)] : []), document.createTextNode(ctx));
    $("title").textContent = shortTitle(s);
    const len = full(s), extra = Math.round((len - dur(t.phase, s)) / 60000);
    $("phase").textContent = s.status === "done" ? `Finished, ${mins(s.focused_minutes)} focused` :
      t.up ? "Open-ended — counting up, no breaks. Finish when you're done." :
      t.phase === "over" ? (s.rounds === 1 ? "Focus done. Tick your goals and finish, or add 5 minutes." : `All ${s.rounds} rounds done. Tick your goals and finish.`) :
      t.bonus ? `Extra focus after all ${s.rounds} rounds, ${mins(Math.round(len / 60000))}` :
      t.phase === "focus" ? `${s.rounds > 1 ? `Round ${t.round} of ${s.rounds}, ` : ""}${mins(s.focus_min)} of focus${extra > 0 ? ` + ${extra} extra` : ""}` :
      `${t.phase === "long_break" ? "Long break" : "Break"} for ${mins(Math.round(len / 60000))}, then round ${t.round + 1}`;
    $("start").textContent = t.running ? "Pause" : t.up ? (upElapsed(t) > 0 ? "Resume" : "Start") : (t.left < len && t.phase !== "over" ? "Resume" : "Start");
    $("tlabel").textContent = t.up ? "focus" : t.phase === "over" ? "session complete" : t.phase === "focus" ? "focus" : "break";
  }
  drawClock();

  const goals = s ? s.goals : [];
  const done = goals.filter((g) => g.done).length;
  $("gsum").textContent = !s ? "Pick a session to see its goals." : goals.length ? `${done} of ${goals.length} done` : "No goals yet. Add one below.";
  $("goals").replaceChildren(...goals.map((g) => {
    const li = el("li");
    if (g.id === justDone) li.className = "just";
    const b = el("button", "goal"); b.type = "button"; b.setAttribute("aria-pressed", String(g.done));
    const box = el("span", "box"); box.innerHTML = CHECK;
    b.append(box, el("span", "gt", g.text));
    b.onclick = () => {
      g.done = !g.done; if (g.done) { g.stuck = false; justDone = g.id; if (Sound) { unlockAudio(); Sound.cue("goal"); } }
      render(); justDone = null;
      write("PATCH", "/api/goals/" + g.id, { done: g.done });
    };
    const st = el("button", "stuck", "stuck"); st.type = "button"; st.setAttribute("aria-pressed", String(g.stuck));
    st.title = "Mark as stuck: Claude adds it to your weak points";
    st.onclick = () => { g.stuck = !g.stuck; render(); write("PATCH", "/api/goals/" + g.id, { stuck: g.stuck }); };
    li.append(b, st);
    return li;
  }));
  $("goalform").hidden = !s;
  $("notes").disabled = !s;
  if (document.activeElement !== $("notes")) $("notes").value = s ? s.notes : "";
  $("finish").disabled = !s;
  $("finish").textContent = s && s.status === "done" ? "Reopen session" : "Finish session";
  $("quick").disabled = !!(has && t.running);

  const item = (x) => {
    const li = el("li"), b = el("button"); b.type = "button";
    if (seen && !seen.has(x.id)) { li.className = "is-new"; seen.add(x.id); }
    b.setAttribute("aria-current", String(x.id === curId));
    if (x.color) b.style.setProperty("--c", x.color);
    const gd = x.goals.filter((g) => g.done).length;
    const name = el("b"); if (x.color) name.append(colorDot(x.color)); name.append(document.createTextNode(shortTitle(x)));
    b.append(name, el("span", "m", x.status === "done" ? `${x.focused_minutes} min` : `${x.rounds > 1 ? x.rounds + " × " : ""}${x.focus_min} min`),
      el("span", "s", [x.context, x.goals.length ? `${gd} of ${x.goals.length} goals` : "", x.status === "active" ? "in progress" : "",
        x.source === "claude" ? "planned by Claude" : ""].filter(Boolean).join(", ")));
    b.onclick = () => select(x.id);
    li.append(b); return li;
  };
  const open = sessions.filter(isOpen), closed = sessions.filter((x) => !isOpen(x));
  $("queue").replaceChildren(...(open.length ? open.map(item) : [el("li", "empty", sessions.length ? "Nothing left. Nice work." : "Nothing planned. Start a quick session, add one below, or ask Claude.")]));
  $("donelist").replaceChildren(...(closed.length ? closed.map(item) : [el("li", "empty", "Finished sessions show up here.")]));
  const focused = closed.reduce((n, x) => n + (x.focused_minutes || 0), 0);
  $("donesum").textContent = focused ? `${mins(focused)} focused` : "";
}

// ---------- rename the current session in place ----------

function rename() {
  const s = cur();
  if (!s || s.status === "done" || $("title-input")) return;
  const h = $("title"), inp = el("input", "title-input");
  inp.id = "title-input"; inp.value = s.title; inp.maxLength = 300; inp.setAttribute("aria-label", "Session name");
  h.hidden = true; h.after(inp); inp.focus(); inp.select();
  let closed = false;
  const close = (save) => {
    if (closed) return; closed = true;
    const v = inp.value.trim(); inp.remove(); h.hidden = false;
    if (save && v && v !== s.title) { s.title = v; render(); write("PATCH", "/api/sessions/" + s.id, { title: v }); }
  };
  inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); close(true); }
    if (e.key === "Escape") { e.preventDefault(); close(false); }
  });
  inp.addEventListener("blur", () => close(true));
}

// ---------- add a session by hand ----------

let optionsLoaded = false;
$("addbox").addEventListener("toggle", async () => {
  if (!$("addbox").open || optionsLoaded) return;
  optionsLoaded = true;
  try {
    const o = await api("GET", "/api/options");
    const sel = $("a-ctx");
    const group = (label, items, prefix) => {
      if (!items.length) return;
      const og = document.createElement("optgroup"); og.label = label;
      for (const x of items) { const op = el("option", null, x.name); op.value = prefix + x.id; og.append(op); }
      sel.append(og);
    };
    group("Courses", o.courses, "c:"); group("Projects", o.projects, "p:");
  } catch (e) { status(e.message); }
});

$("addform").addEventListener("submit", async (e) => {
  e.preventDefault();
  const ctx = $("a-ctx").value;
  const body = {
    title: $("a-title").value.trim(),
    focus_min: +$("a-focus").value || 25, break_min: +$("a-break").value || 5, rounds: +$("a-rounds").value || 4,
    goals: $("a-goals").value.split("\n").map((g) => g.trim()).filter(Boolean).slice(0, 20),
  };
  if (ctx.startsWith("c:")) body.course_id = ctx.slice(2);
  if (ctx.startsWith("p:")) body.project_id = ctx.slice(2);
  const made = await write("POST", "/api/sessions", body);
  if (made) {
    e.target.reset(); $("addbox").open = false;
    if (!t || !t.running) { curId = made.id; t = fresh(made); persist(); render(); }
  }
});

$("goalform").addEventListener("submit", (e) => {
  e.preventDefault();
  const s = cur(), text = $("goaltext").value.trim();
  if (!s || !text) return;
  $("goaltext").value = "";
  write("POST", "/api/sessions/" + s.id + "/goals", { text });
});

// ---------- wiring ----------

$("start").onclick = () => (cur() && t ? startPause() : quickStart());
$("quick").onclick = quickStart;
$("qlen").onchange = () => { const v = $("qlen").value; quickOpen = v === "open"; if (!quickOpen) quickLen = +v || 25; persist(); render(); };
$("rename").onclick = rename;
$("title").onclick = rename;
$("skip").onclick = () => { if (!t) return; if (t.running) recordStretch(Date.now(), false); t.running = false; advance(false); };
$("reset").onclick = () => {
  const s = cur(); if (!s || !t) return;
  if (t.running) recordStretch(Date.now(), false);
  Object.assign(t, { running: false, left: dur(t.phase, s), full: 0, bonus: false }); cancelChime(); persist(); render();
};
$("auto").onchange = persist;
$("plus5").onclick = addFive;
$("extend").onchange = () => { if (t && t.running && !t.up) scheduleChime(t.endsAt - Date.now()); persist(); render(); };
$("finish").onclick = finishOrReopen;
$("notes").oninput = () => { clearTimeout(notesTimer); notesFor = curId; notesTimer = setTimeout(flushNotes, 1000); };
$("notes").onblur = flushNotes;
document.addEventListener("pointerdown", unlockAudio, { once: true });
document.addEventListener("keydown", (e) => {
  if (e.code === "Space" && !/^(INPUT|TEXTAREA|BUTTON|SELECT|SUMMARY|A)$/.test(document.activeElement.tagName)) {
    e.preventDefault(); if (cur() && t) startPause(); else quickStart();
  }
});
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && !(t && t.running)) load(); });
// Something changed elsewhere (Claude planned a session, another tab ticked a goal): fetch the day again.
document.addEventListener("pomodoro:remote", () => load());
window.addEventListener("pagehide", flushNotes);

// ---------- sound settings (this device) ----------
if (Sound) {
  const p = Sound.prefs();
  $("s-chime").checked = p.chime; $("s-cues").checked = p.cues; $("s-tick").checked = p.tick;
  $("s-noise").value = p.noise; $("s-volume").value = Math.round(p.volume * 100);
  const saveSound = (what) => {
    Sound.save({ chime: $("s-chime").checked, cues: $("s-cues").checked, tick: $("s-tick").checked,
                 noise: $("s-noise").value, volume: +$("s-volume").value / 100 });
    if (what) Sound.preview(what);
  };
  $("s-chime").onchange = () => saveSound($("s-chime").checked ? "chime" : null);
  $("s-cues").onchange = () => saveSound($("s-cues").checked ? "start" : null);
  $("s-tick").onchange = () => saveSound($("s-tick").checked ? "tick" : null);
  $("s-noise").onchange = () => saveSound($("s-noise").value);
  $("s-volume").onchange = () => saveSound("chime");
  for (const b of document.querySelectorAll("[data-hear]")) b.onclick = () => { Sound.unlock(); Sound.preview(b.dataset.hear); };
} else {
  $("soundbox").hidden = true;
}

load().then(() => {
  const q = new URLSearchParams(location.search);
  if (q.get("start") === "quick") {
    history.replaceState(null, "", "/");
    if (!(t && t.running)) quickStart();
  }
});
}
