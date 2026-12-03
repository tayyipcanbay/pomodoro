// Post-processing for TikZJax output, so the SVG works on its own inside an <img>:
//  1. Text becomes outlines. TikZJax writes text in TeX's own font encodings (cmmi10 "¼" is π); without the
//     TeX fonts every label would show the wrong glyph, and an <img> can't load fonts. So each <text> is
//     replaced by a <path> drawn from the bundled BaKoMa Computer Modern fonts.
//  2. An allow-list clean-up. TikZ can pass raw SVG through (\special), so a figure's source could smuggle in
//     <script>, <foreignObject>, <image href=…> or event handlers. Only plain drawing elements and attributes
//     survive, and references may only point inside the figure (#id). The app shows figures as <img>, where
//     SVG can't run scripts anyway; this is the second lock.
import { readdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { JSDOM } from "jsdom";
import opentype from "opentype.js";

const require = createRequire(import.meta.url);
const FONT_DIR = join(dirname(require.resolve("node-tikzjax/package.json")), "css", "bakoma", "ttf");
const FONT_NAMES = new Set(readdirSync(FONT_DIR).filter((f) => f.endsWith(".ttf")).map((f) => f.slice(0, -4)));
const fonts = new Map();

function font(name) {
  if (!/^[a-z0-9]{2,24}$/.test(name) || !FONT_NAMES.has(name)) return null;
  if (!fonts.has(name)) fonts.set(name, opentype.loadSync(join(FONT_DIR, name + ".ttf")));
  return fonts.get(name);
}

const SVG_NS = "http://www.w3.org/2000/svg";
const ELEMENTS = new Set(["svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "defs",
  "clipPath", "mask", "linearGradient", "radialGradient", "stop", "pattern", "use", "symbol", "marker", "title", "desc"]);
const ATTRS = new Set(["xmlns", "id", "width", "height", "viewBox", "preserveAspectRatio", "transform", "d", "x", "y",
  "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "fx", "fy", "points", "fill", "fill-opacity", "fill-rule",
  "stroke", "stroke-width", "stroke-opacity", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit",
  "stroke-dasharray", "stroke-dashoffset", "opacity", "clip-path", "clip-rule", "clipPathUnits", "mask",
  "maskUnits", "maskContentUnits", "gradientUnits", "gradientTransform", "spreadMethod", "offset", "stop-color",
  "stop-opacity", "patternUnits", "patternContentUnits", "patternTransform", "markerWidth", "markerHeight",
  "markerUnits", "refX", "refY", "orient", "marker-start", "marker-mid", "marker-end", "href", "xlink:href",
  "visibility", "display", "color"]);
const LOCAL_REF = /^#[A-Za-z0-9_.:-]{1,200}$/;
const LOCAL_URL = /^url\(#[A-Za-z0-9_.:-]{1,200}\)$/;
const BAD_VALUE = /javascript:|data:|vbscript:|expression\(|@import|<|>/i;

function inherited(el, attr) {
  for (let n = el; n && n.nodeType === 1; n = n.parentNode) {
    const v = n.getAttribute(attr);
    if (v != null && v !== "") return v;
  }
  return null;
}

// Replace every <text> (and its <tspan>s) with outline paths. Returns a list of warnings.
function textToPaths(doc) {
  const warnings = [];
  for (const t of Array.from(doc.getElementsByTagName("text"))) {
    const family = (inherited(t, "font-family") || "").replace(/["']/g, "").trim();
    const size = parseFloat(inherited(t, "font-size") || "10");
    const f = font(family);
    const runs = [];
    const tspans = Array.from(t.getElementsByTagName("tspan"));
    if (tspans.length) {
      for (const s of tspans) runs.push({ text: s.textContent, x: s.getAttribute("x") ?? t.getAttribute("x"), y: s.getAttribute("y") ?? t.getAttribute("y") });
    } else {
      runs.push({ text: t.textContent, x: t.getAttribute("x"), y: t.getAttribute("y") });
    }
    if (!f || !Number.isFinite(size) || size <= 0 || size > 500) {
      if (runs.some((r) => r.text.trim())) warnings.push(`A label in font "${family || "?"}" can't be drawn and was left out.`);
      t.remove();
      continue;
    }
    const g = doc.createElementNS(SVG_NS, "g");
    for (const a of ["transform", "fill", "fill-opacity", "opacity"]) {
      const v = t.getAttribute(a);
      if (v != null) g.setAttribute(a, v);
    }
    g.setAttribute("stroke", "none");
    for (const r of runs) {
      const x = parseFloat(r.x || "0"), y = parseFloat(r.y || "0");
      if (!r.text || !Number.isFinite(x) || !Number.isFinite(y)) continue;
      const d = f.getPath(r.text, x, y, size, { kerning: false }).toPathData(2);
      if (!d) continue;
      const p = doc.createElementNS(SVG_NS, "path");
      p.setAttribute("d", d);
      g.appendChild(p);
    }
    t.replaceWith(g);
  }
  return warnings;
}

function clean(el) {
  for (const child of Array.from(el.childNodes)) {
    if (child.nodeType === 1) {
      if (!ELEMENTS.has(child.localName) || (child.namespaceURI && child.namespaceURI !== SVG_NS)) { child.remove(); continue; }
      clean(child);
    } else if (child.nodeType !== 3 || el.localName !== "title" && el.localName !== "desc") {
      child.remove();                               // comments, CDATA, stray text, processing instructions
    }
  }
  for (const a of Array.from(el.attributes)) {
    const name = a.name, v = a.value.trim();
    if (!ATTRS.has(name)) { el.removeAttribute(name); continue; }
    if (name === "href" || name === "xlink:href") { if (!LOCAL_REF.test(v)) el.removeAttribute(name); continue; }
    if (/url\(/i.test(v) && !LOCAL_URL.test(v)) { el.removeAttribute(name); continue; }
    if (BAD_VALUE.test(v)) el.removeAttribute(name);
  }
}

const num = (v) => { const n = parseFloat(v); return Number.isFinite(n) && n > 0 ? n : null; };

// raw SVG string from TikZJax → { svg, width, height, warnings }
export function finishSvg(raw) {
  const dom = new JSDOM(raw, { contentType: "image/svg+xml" });
  const doc = dom.window.document;
  const root = doc.documentElement;
  if (!root || root.localName !== "svg" || doc.getElementsByTagName("parsererror").length) {
    throw new Error("The figure produced no drawing.");
  }
  const warnings = textToPaths(doc);
  clean(root);
  root.setAttribute("xmlns", SVG_NS);
  const width = num(root.getAttribute("width")), height = num(root.getAttribute("height"));
  if (!width || !height) throw new Error("The figure is empty. Draw something inside the picture.");
  const svg = new dom.window.XMLSerializer().serializeToString(root);
  return { svg, width, height, warnings };
}
