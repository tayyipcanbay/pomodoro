// Sounds for the timer, made in the browser (Web Audio): bell-like cues on start / pause / goal / finish and when a stretch ends,
// optional soft ticking and background noise while focusing. Settings are saved on this device.
"use strict";
window.PomodoroSound = (() => {
  const KEY = "pomodoro:sound";
  const DEFAULTS = { chime: true, cues: true, tick: false, noise: "off", volume: 0.6 };
  let ctx = null, master = null, noiseNode = null, noiseGain = null, noiseKind = "off";
  let tickTimer = null, ticksUntil = 0, tickSources = [], tickBuffer = null, wantAmbience = false;
  const listeners = new Set();

  // Only one tab makes continuous sound (ticking / noise) at a time, otherwise several open tabs
  // each schedule their own and you hear double/triple ticking. The visible, focused tab owns it.
  const TAB = Math.random().toString(36).slice(2);
  const OWNER = "pomodoro:audio-owner";
  const canOwn = () => document.visibilityState === "visible" && document.hasFocus();
  function owner() { try { return JSON.parse(localStorage.getItem(OWNER) || "null"); } catch { return null; } }
  const owns = () => { const o = owner(); return !o || o.id === TAB || Date.now() - o.ts > 3000; };
  function claim() { try { localStorage.setItem(OWNER, JSON.stringify({ id: TAB, ts: Date.now() })); } catch { /* private mode */ } }
  function release() { const o = owner(); if (o && o.id === TAB) { try { localStorage.removeItem(OWNER); } catch { /* ignore */ } } }

  function prefs() {
    try { return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { ...DEFAULTS }; }
  }
  function save(p) {
    try { localStorage.setItem(KEY, JSON.stringify(p)); } catch { /* private mode */ }
    if (master) master.gain.setTargetAtTime(p.volume, ctx.currentTime, 0.05);
    ambience(wantAmbience);
  }

  // Browsers only allow sound after the user clicked or pressed a key on the page.
  function context() {
    if (!ctx) {
      try {
        ctx = new (window.AudioContext || window.webkitAudioContext)();
        master = ctx.createGain(); master.gain.value = prefs().volume; master.connect(ctx.destination);
        ctx.onstatechange = () => listeners.forEach((f) => f());
      } catch { ctx = null; }
    }
    return ctx;
  }
  function unlock() { const c = context(); if (c && c.state !== "running") c.resume().then(() => ambience(wantAmbience)).catch(() => {}); }
  const blocked = () => !ctx || ctx.state !== "running";
  ["pointerdown", "keydown"].forEach((ev) => document.addEventListener(ev, unlock, { passive: true }));

  function tone(freq, at, len, peak, type = "sine", dest = null) {
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.type = type; o.frequency.value = freq; o.connect(g); g.connect(dest || master);
    g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(peak, at + 0.012);
    g.gain.exponentialRampToValueAtTime(0.0001, at + len);
    o.start(at); o.stop(at + len + 0.03);
    return o;
  }

  // A little room around the cues: a short generated reverb, mixed in quietly.
  let room = null;
  function roomBus() {
    if (room) return room;
    const len = Math.floor(ctx.sampleRate * 1.6), ir = ctx.createBuffer(2, len, ctx.sampleRate);
    for (let ch = 0; ch < 2; ch++) {
      const d = ir.getChannelData(ch);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 3.2);
    }
    const conv = ctx.createConvolver(), wet = ctx.createGain(), dry = ctx.createGain();
    conv.buffer = ir; wet.gain.value = 0.22; dry.gain.value = 1;
    conv.connect(wet); wet.connect(master); dry.connect(master); dry.connect(conv);
    room = dry;
    return room;
  }

  // A bell: a few inharmonic partials that fade at different speeds (warmer than a plain beep).
  function bell(freq, at, len, peak) {
    const out = roomBus();
    return [[1, 1, 1], [2, 0.32, 0.6], [2.76, 0.2, 0.42], [5.4, 0.07, 0.24]]
      .map(([ratio, amp, decay]) => tone(freq * ratio, at, len * decay, peak * amp, "sine", out));
  }
  // A soft wooden knock, for "break is over".
  function knock(at, peak) {
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.type = "triangle"; o.frequency.setValueAtTime(320, at); o.frequency.exponentialRampToValueAtTime(140, at + 0.09);
    g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(peak, at + 0.004); g.gain.exponentialRampToValueAtTime(0.0001, at + 0.16);
    o.connect(g); g.connect(roomBus()); o.start(at); o.stop(at + 0.2);
    return [o];
  }

  const NOTE = { C5: 523.25, D5: 587.33, E5: 659.25, G5: 783.99, A5: 880, B5: 987.77, C6: 1046.5, D6: 1174.66, E6: 1318.51, G6: 1567.98, C7: 2093 };
  const CHIMES = ["end", "breakEnd", "complete"];

  // start: two notes up · pause: two notes down · goal: one small high note · finish: a warm chord
  // end (focus round over): three rising bells · breakEnd: two knocks and a bell · complete (last round): a full arpeggio
  function play(kind, at) {
    const n = NOTE;
    switch (kind) {
      case "start": return [...bell(n.C5, at, 0.9, 0.16), ...bell(n.G5, at + 0.11, 1.1, 0.14)];
      case "pause": return [...bell(n.G5, at, 0.7, 0.11), ...bell(n.D5, at + 0.1, 0.9, 0.1)];
      case "goal": return bell(n.E6, at, 0.5, 0.07);
      case "breakEnd": return [...knock(at, 0.5), ...knock(at + 0.16, 0.42), ...bell(n.C5, at + 0.36, 1.3, 0.2)];
      case "complete": return [n.C5, n.E5, n.G5, n.C6].flatMap((f, i) => bell(f, at + i * 0.17, i === 3 ? 2.6 : 1.4, i === 3 ? 0.26 : 0.2));
      case "finish": return [...[n.C5, n.E5, n.G5].flatMap((f, i) => bell(f, at + i * 0.04, 2.2, 0.15)), ...bell(n.C7, at + 0.22, 1.2, 0.05)];
      default: return [[0, n.G5], [0.28, n.B5], [0.56, n.D6]].flatMap(([d, f]) => bell(f, at + d, 1.5, 0.26));   // "end"
    }
  }

  function cue(kind, inMs = 0) {
    const p = prefs();
    if (!(CHIMES.includes(kind) ? p.chime : p.cues) || !context()) return [];
    return play(kind, ctx.currentTime + Math.max(0, inMs) / 1000 + 0.01);
  }

  // ---------- ticking: short clicks scheduled ahead on the audio clock (keeps time in background tabs) ----------
  function clickBuffer() {
    if (tickBuffer) return tickBuffer;
    const len = Math.floor(ctx.sampleRate * 0.012);
    tickBuffer = ctx.createBuffer(1, len, ctx.sampleRate);
    const d = tickBuffer.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 4);
    return tickBuffer;
  }
  function topUpTicks() {
    const ahead = ctx.currentTime + 30;
    if (ticksUntil < ctx.currentTime) ticksUntil = Math.ceil(ctx.currentTime) + 0.05;
    while (ticksUntil < ahead) {
      const src = ctx.createBufferSource(), f = ctx.createBiquadFilter(), g = ctx.createGain();
      src.buffer = clickBuffer(); f.type = "bandpass"; f.frequency.value = 2600; f.Q.value = 1.2;
      g.gain.value = 0.22; src.connect(f); f.connect(g); g.connect(master);
      src.start(ticksUntil); tickSources.push(src);
      src.onended = () => { tickSources = tickSources.filter((x) => x !== src); };
      ticksUntil += 1;
    }
  }
  function stopTicks() {
    clearInterval(tickTimer); tickTimer = null; ticksUntil = 0;
    tickSources.forEach((s) => { try { s.stop(); } catch { /* ended */ } }); tickSources = [];
  }

  // ---------- noise: white (bright), pink (softer), brown (deep, like a distant waterfall) ----------
  function noiseBuffer(kind) {
    const len = ctx.sampleRate * 4, buf = ctx.createBuffer(1, len, ctx.sampleRate), d = buf.getChannelData(0);
    let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0, last = 0;
    for (let i = 0; i < len; i++) {
      const w = Math.random() * 2 - 1;
      if (kind === "white") d[i] = w * 0.5;
      else if (kind === "pink") {
        b0 = 0.99886 * b0 + w * 0.0555179; b1 = 0.99332 * b1 + w * 0.0750759; b2 = 0.969 * b2 + w * 0.153852;
        b3 = 0.8665 * b3 + w * 0.3104856; b4 = 0.55 * b4 + w * 0.5329522; b5 = -0.7616 * b5 - w * 0.016898;
        d[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + w * 0.5362) * 0.11; b6 = w * 0.115926;
      } else { last = (last + 0.02 * w) / 1.02; d[i] = last * 3.5; }
    }
    return buf;
  }
  function startNoise(kind) {
    if (noiseKind === kind && noiseNode) return;
    stopNoise();
    noiseKind = kind;
    noiseNode = ctx.createBufferSource(); noiseNode.buffer = noiseBuffer(kind); noiseNode.loop = true;
    noiseGain = ctx.createGain(); noiseGain.gain.value = 0.0001;
    noiseNode.connect(noiseGain); noiseGain.connect(master); noiseNode.start();
    noiseGain.gain.setTargetAtTime(kind === "white" ? 0.16 : 0.3, ctx.currentTime, 0.6);   // fade in
  }
  function stopNoise() {
    if (!noiseNode) return;
    const n = noiseNode, g = noiseGain;
    g.gain.setTargetAtTime(0.0001, ctx.currentTime, 0.25);
    setTimeout(() => { try { n.stop(); } catch { /* ended */ } }, 900);
    noiseNode = null; noiseGain = null; noiseKind = "off";
  }

  // Call with true while focus is running, false otherwise.
  function ambience(on) {
    wantAmbience = on;
    if (!context()) return;
    const p = prefs();
    const active = on && canOwn() && owns();   // only the focused tab plays, so tabs don't stack
    if (active) claim();
    if (active && p.tick && ctx.state === "running") { if (!tickTimer) { topUpTicks(); tickTimer = setInterval(topUpTicks, 5000); } }
    else stopTicks();
    if (active && p.noise !== "off" && ctx.state === "running") startNoise(p.noise); else stopNoise();
    listeners.forEach((f) => f());
  }
  // Re-decide ownership when this tab gains or loses focus/visibility.
  ["focus", "blur"].forEach((ev) => window.addEventListener(ev, () => ambience(wantAmbience)));
  document.addEventListener("visibilitychange", () => ambience(wantAmbience));
  window.addEventListener("pagehide", () => { stopTicks(); stopNoise(); release(); });

  // A short sample while choosing settings: three ticks, two seconds of noise, or the chime.
  function preview(what) {
    if (!context()) return;
    unlock();
    const at = ctx.currentTime + 0.05;
    if (what === "tick") {
      for (let i = 0; i < 3; i++) {
        const src = ctx.createBufferSource(), f = ctx.createBiquadFilter(), g = ctx.createGain();
        src.buffer = clickBuffer(); f.type = "bandpass"; f.frequency.value = 2600; g.gain.value = 0.22;
        src.connect(f); f.connect(g); g.connect(master); src.start(at + i);
      }
    } else if (what === "chime") {
      play("end", at);
    } else if (["start", "pause", "goal", "finish", "complete", "breakEnd"].includes(what)) {
      play(what, at);
    } else if (["white", "pink", "brown"].includes(what) && !(wantAmbience && prefs().noise === what)) {
      startNoise(what);
      setTimeout(() => { if (!(wantAmbience && prefs().noise === noiseKind)) stopNoise(); }, 2200);
    }
  }

  // True when the user wants ticking or noise right now but the browser is still waiting for a click.
  const waiting = () => wantAmbience && blocked() && (prefs().tick || prefs().noise !== "off");

  return { prefs, save, cue, ambience, unlock, context, waiting, preview, onChange: (f) => listeners.add(f) };
})();
