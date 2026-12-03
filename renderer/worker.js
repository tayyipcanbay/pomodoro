// Runs TeX for one figure at a time. The server starts this as a child process and kills it if a figure takes
// too long (TeX can loop forever), so a bad figure never blocks the next one.
// TeX runs as WebAssembly with an in-memory file system holding only the bundled TeX files: it can't read or
// write anything on this machine, and it has no network.
import * as tikzjax from "node-tikzjax";
import { finishSvg } from "./svg.js";

const lib = typeof tikzjax.load === "function" ? tikzjax : tikzjax.default;
const { load, tex, dvi2svg } = lib;

// Packages bundled with TikZJax. Anything else isn't available, so we say so instead of failing obscurely.
export const PACKAGES = new Set(["amsmath", "amssymb", "amsfonts", "amstext", "array", "pgfplots", "tikz-cd",
  "circuitikz", "chemfig", "tikz-3dplot"]);
const MAX_SVG = 1_500_000;

// The block's text → TeX input. Returns { body, packages, offset } or throws a user-facing Error.
export function buildDocument(source) {
  const packages = { amsmath: "", amssymb: "" };
  const kept = [];
  for (const line of source.replace(/\r\n?/g, "\n").split("\n")) {
    const t = line.trim();
    if (/^\\documentclass\b/.test(t) || /^\\(begin|end)\{document\}$/.test(t)) { kept.push(""); continue; }
    const use = t.match(/^\\usepackage\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}\s*$/);
    if (use) {
      for (const name of use[2].split(",").map((s) => s.trim()).filter(Boolean)) {
        if (!PACKAGES.has(name)) throw new Error(`Package "${name}" isn't available. Available: ${[...PACKAGES].join(", ")}.`);
        packages[name] = (use[1] || "").replace(/[{}\\]/g, "");
      }
      kept.push("");
      continue;
    }
    if (/\\usepackage\b|\\documentclass\b|\\(begin|end)\{document\}/.test(t)) {
      throw new Error("Put \\usepackage lines on their own line, and leave out \\documentclass and \\begin{document}.");
    }
    kept.push(line);
  }
  let body = kept.join("\n");
  if (/\\begin\s*\{axis\}|\\addplot|\\begin\s*\{(semilog[xy]axis|loglogaxis|polaraxis)\}/.test(body)) packages.pgfplots ??= "";
  if (/\\begin\s*\{tikzcd\}/.test(body)) packages["tikz-cd"] ??= "";
  if (/\\begin\s*\{circuitikz\}/.test(body)) packages.circuitikz ??= "";
  if (/\\chemfig\b/.test(body)) packages.chemfig ??= "";
  if (/\\tdplot/.test(body)) packages["tikz-3dplot"] ??= "";
  if (!body.trim()) throw new Error("The figure is empty.");
  // Lines before the user's first line: the preamble line, then \begin{document}.
  let offset = 2;
  if (!/\\begin\s*\{(tikzpicture|tikzcd|circuitikz)\}|\\chemfig\b/.test(body)) {
    body = "\\begin{tikzpicture}\n" + body + "\n\\end{tikzpicture}";
    offset += 1;
  }
  return { body, packages, offset };
}

// The first TeX error, with the line number in the user's own figure.
export function texError(log, offset) {
  const lines = log.split("\n");
  const i = lines.findIndex((l) => l.startsWith("! ") && !l.startsWith("! Emergency stop"));
  if (i < 0) return "TeX couldn't draw this figure.";
  let msg = lines[i].slice(2).trim().replace(/\.$/, "");
  for (let j = i + 1; j < Math.min(lines.length, i + 12); j++) {
    const m = lines[j].match(/^l\.(\d+)\s?(.*)$/);
    if (m) {
      const n = Number(m[1]) - offset;
      msg += n > 0 ? ` (line ${n}: ${m[2].trim().slice(0, 80)})` : "";
      break;
    }
  }
  return msg.slice(0, 300);
}

async function render(source) {
  const { body, packages, offset } = buildDocument(source);
  const pre = packages.pgfplots !== undefined ? "\\pgfplotsset{compat=1.16}" : "";
  const log = [];
  const orig = console.log;
  console.log = (...a) => { if (log.length < 4000) log.push(a.join(" ")); };
  let dvi;
  try {
    dvi = await tex("\\begin{document}\n" + body + "\n\\end{document}\n", { showConsole: true, texPackages: packages, addToPreamble: pre });
  } catch {
    dvi = null;
  } finally {
    console.log = orig;
  }
  const text = log.join("\n");
  if (!dvi || /^! /m.test(text)) return { ok: false, kind: "tex", error: texError(text, offset) };
  const raw = await dvi2svg(dvi);
  if (raw.length > MAX_SVG * 2) return { ok: false, kind: "too_big", error: "The figure is too detailed. Use fewer samples or plots." };
  const out = finishSvg(raw);
  if (out.svg.length > MAX_SVG) return { ok: false, kind: "too_big", error: "The figure is too detailed. Use fewer samples or plots." };
  return { ok: true, ...out };
}

if (process.env.FIGURE_WORKER === "1" && process.send) {
  await load();
  process.on("message", async ({ id, source }) => {
    let reply;
    try { reply = await render(source); }
    catch (e) { reply = { ok: false, kind: "input", error: String(e && e.message || e).slice(0, 300) }; }
    process.send({ id, ...reply });
  });
  process.send({ ready: true });
}
