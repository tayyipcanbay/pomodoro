"""Markdown → safe HTML for notes: LaTeX maths as MathML, highlighted code, foldable solutions.

Everything is done on the server, so the page needs no scripts and the strict CSP stays as it is.
Safety: raw HTML in Markdown is escaped, every formula is sanitized on its own, and the finished HTML
goes through an allow-list sanitizer (nh3) once more.

Syntax (also told to Claude):
  $x^2$ inline maths · $$\\int_0^1 f$$ display maths · ```python fenced code
  ::: solution / ::: hint            → folded, click to open
  ::: definition / theorem / example / note / warning   → labelled box
  - [ ] task / - [x] done            → checkboxes (read only)
  ```tikz [caption]                  → a figure (TikZ / pgfplots), drawn as SVG by the figure renderer (app/figures.py)

Figures: the Markdown step only leaves a marker for each ```tikz block; markdown() then swaps each marker for the
drawn figure (an <img> of /figures/<key>.svg), its error, or a "not drawn yet" box. Drawing happens when a note is
saved or previewed, never while a page is shown.
"""

import hashlib
import re
import threading
import time
import xml.etree.ElementTree as ET
from collections import OrderedDict
from html import escape, unescape

import nh3
from latex2mathml.converter import convert as latex_to_mathml
from markdown_it import MarkdownIt
from markupsafe import Markup
from mdit_py_plugins.container import container_plugin
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.tasklists import tasklists_plugin
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

MATH_TAGS = {"math", "mrow", "mi", "mn", "mo", "ms", "mtext", "mspace", "msub", "msup", "msubsup", "mfrac", "msqrt",
             "mroot", "mover", "munder", "munderover", "mtable", "mtr", "mtd", "mstyle", "mpadded", "mphantom",
             "menclose", "merror"}
MATH_ATTRS = {"display", "mathvariant", "stretchy", "fence", "form", "accent", "accentunder", "separator", "lspace",
              "rspace", "columnalign", "rowspacing", "columnspacing", "displaystyle", "scriptlevel", "linethickness",
              "width", "height", "depth", "notation", "movablelimits", "largeop", "symmetric", "minsize", "maxsize", "xmlns"}
HTML_TAGS = {"p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em", "s", "del", "code", "pre", "blockquote",
             "ul", "ol", "li", "a", "img", "table", "thead", "tbody", "tr", "th", "td", "span", "div", "details", "summary",
             "input", "sup", "sub"}
ATTRS = {
    **{t: MATH_ATTRS for t in MATH_TAGS},
    "a": {"href", "title"}, "img": {"src", "alt", "title"}, "ol": {"start"}, "th": {"style"}, "td": {"style"},
    "code": {"class"}, "span": {"class"}, "div": {"class"}, "pre": {"class"}, "details": {"class"}, "li": {"class"},
    "ul": {"class"}, "input": {"type", "checked", "disabled", "class"}, "summary": {"class"},
}
CALLOUTS = {"solution": ("Solution", True), "hint": ("Hint", True), "definition": ("Definition", False),
            "theorem": ("Theorem", False), "example": ("Example", False), "note": ("Note", False),
            "warning": ("Watch out", False)}
_fmt = HtmlFormatter(nowrap=True)
PRIME = re.compile(r"<msup>(<mi>[^<]{1,12}</mi>)<mi>([′″‴]|&#x0203[234];)</mi></msup>")


# Converting maths is the slow part. A note can show this many formulas; after that (or for one absurdly long
# formula) the TeX is shown as code, so no note can tie the server up.
MAX_FORMULAS, MAX_FORMULA_CHARS = 3000, 5000
_count = threading.local()


def _math(latex: str, display: bool) -> str:
    _count.n = getattr(_count, "n", 0) + 1
    if _count.n > MAX_FORMULAS:                       # plain text, no markup: past the limit, output can't grow
        return escape(("$$" if display else "$") + latex + ("$$" if display else "$"))
    if len(latex) > MAX_FORMULA_CHARS:
        return f'<code class="math-error" title="Too much maths to show in one note">{escape(latex)}</code>'
    latex = latex.replace(r"\begin{aligned}", r"\begin{align*}").replace(r"\end{aligned}", r"\end{align*}")
    try:
        raw = latex_to_mathml(latex, display="block" if display else "inline")
    except Exception:
        return f'<code class="math-error" title="This formula could not be shown">{escape(latex)}</code>'
    raw = PRIME.sub(r'\1<mo lspace="0" rspace="0">\2</mo>', raw)    # y' as y′ next to the letter, not a tiny superscript
    raw = _space_operators(raw, display)
    return nh3.clean(raw, tags=MATH_TAGS, attributes={t: MATH_ATTRS for t in MATH_TAGS}, url_schemes=set(),
                     link_rel=None, strip_comments=True)


# latex2mathml writes a few operators as identifiers (<mi>±</mi>), so browsers set them without spacing, and it
# leaves function names (\sin, \log, \det …) without the thin space TeX puts after them ("sinθ" instead of "sin θ").
_ML = "{http://www.w3.org/1998/Math/MathML}"
ET.register_namespace("", _ML[1:-1])
OPERATOR_CHARS = {"±": "±", "∓": "∓", "⧵": "∖", "∖": "∖", "¬": "¬", "×": "×", "÷": "÷", "⋅": "⋅", "·": "·",
                  "∘": "∘", "∗": "∗", "⊕": "⊕", "⊗": "⊗", "⊖": "⊖", "⊙": "⊙", "∧": "∧", "∨": "∨"}
FUNCTION_NAMES = {"arccos", "arcsin", "arctan", "arg", "cos", "cosh", "cot", "coth", "csc", "deg", "det", "dim", "exp",
                  "gcd", "hom", "inf", "ker", "lg", "lim", "liminf", "limsup", "ln", "log", "max", "min", "Pr", "sec",
                  "sin", "sinh", "sup", "tan", "tanh", "lim inf", "lim sup"}
OPENING = {"(", "[", "{", "|", "‖", "⟨", "⌊", "⌈"}
CLOSING = {")", "]", "}", "⟩", "⌋", "⌉"}
SCRIPTED = {_ML + t for t in ("msub", "msup", "msubsup", "munder", "mover", "munderover")}


def _is_function(el) -> bool:
    if el.tag in SCRIPTED and len(el):
        return _is_function(el[0])
    text = (el.text or "").strip()
    if el.tag == _ML + "mi":
        return text in FUNCTION_NAMES
    return el.tag == _ML + "mo" and len(text) > 1 and text.replace(" ", "").isalpha()   # \det, \operatorname{rank}


LIMIT_NAMES = {"lim", "liminf", "limsup", "lim inf", "lim sup", "max", "min", "sup", "inf", "det", "gcd", "Pr"}


def _space_operators(raw: str, display: bool = False) -> str:
    # raw is latex2mathml's output, which escapes the user's text; it never has a DOCTYPE or entity declarations.
    # Refuse any that slipped in anyway, so no XML entity expansion can happen here.
    if "<!" in raw:
        return raw
    try:
        # Safe: see above, and the result is sanitized again by nh3.
        root = ET.fromstring(raw)  # noqa: S314  # nosec B314
    except ET.ParseError:
        return raw
    changed = False
    if display:                                   # $$\lim_{n\to\infty}$$: the limit goes under, as in TeX
        for el in root.iter(_ML + "msub"):
            if len(el) == 2 and (el[0].text or "").strip() in LIMIT_NAMES and el[0].tag in (_ML + "mo", _ML + "mi"):
                el.tag, changed = _ML + "munder", True
    for parent in list(root.iter()):
        kids = list(parent)
        for i, el in enumerate(kids):
            if el.tag == _ML + "mi" and (el.text or "") in OPERATOR_CHARS and len(el) == 0:
                el.tag, el.text, changed = _ML + "mo", OPERATOR_CHARS[el.text], True
            if parent.tag in SCRIPTED or not _is_function(el):     # inside sin² the script itself stays put
                continue
            head = el
            while head.tag in SCRIPTED and len(head):
                head = head[0]
            if head.tag == _ML + "mo":                # operator names get TeX's spacing, not the browser's default
                head.set("lspace", "0")
                head.set("rspace", "0")
            nxt = kids[i + 1] if i + 1 < len(kids) else None
            if nxt is not None and not (nxt.tag == _ML + "mo" and (nxt.text or "").strip() in OPENING):
                gap = ET.Element(_ML + "mspace", {"width": "0.1667em"})
                parent.insert(list(parent).index(el) + 1, gap)
            prev = kids[i - 1] if i > 0 else None       # "i sin θ": TeX also spaces a letter from the name before it
            ordinary = prev is not None and prev.tag not in (_ML + "mo", _ML + "mspace") and not _is_function(prev)
            closing = prev is not None and prev.tag == _ML + "mo" and (prev.text or "").strip() in CLOSING
            if ordinary or closing:
                gap = ET.Element(_ML + "mspace", {"width": "0.1667em"})
                parent.insert(list(parent).index(el), gap)
            changed = True
    return ET.tostring(root, encoding="unicode") if changed else raw


# Code highlighting (Pygments). Some lexers take quadratic time on odd input (a 20 KB block of spaces in one of
# them takes 40 s), so: only these languages, only blocks and lines up to a size, and only so much code per note.
# Everything else is shown as plain code. tests/test_notes.py times every language here on hostile input,
# including many short lines (C# is left out: its lexer is quadratic in the number of lines).
HIGHLIGHT = frozenset("""
python py python3 c cpp c++ java javascript js typescript ts rust rs go golang sql bash sh shell zsh console json
yaml yml toml latex tex matlab octave r julia haskell hs kotlin scala html css xml diff ocaml fortran
lisp scheme racket prolog lua php ruby rb swift dart elixir erlang zig coq lean verilog vhdl nasm cmake dockerfile
ini graphql stan mathematica wolfram powershell make makefile
""".split())
MAX_HIGHLIGHT_BLOCK, MAX_HIGHLIGHT_LINE, MAX_HIGHLIGHT_NOTE = 6000, 300, 30_000
MAX_HIGHLIGHT_LINES, MAX_HIGHLIGHT_NOTE_LINES = 300, 2000
HIGHLIGHT_SECONDS = 1.0                              # per note; later blocks are shown plain


def _code(code: str, lang: str, _attrs) -> str:
    lang = (lang or "").strip().split()[0].lower() if lang else ""
    if lang not in HIGHLIGHT:
        return ""                                    # markdown-it escapes it as plain code
    used, used_lines = getattr(_count, "code", 0), getattr(_count, "lines", 0)
    lines = code.rstrip("\n").split("\n")
    if (len(code) > MAX_HIGHLIGHT_BLOCK or used + len(code) > MAX_HIGHLIGHT_NOTE
            or len(lines) > MAX_HIGHLIGHT_LINES or used_lines + len(lines) > MAX_HIGHLIGHT_NOTE_LINES
            or any(len(line) > MAX_HIGHLIGHT_LINE for line in lines)
            or getattr(_count, "seconds", 0.0) > HIGHLIGHT_SECONDS):
        return ""
    _count.code, _count.lines = used + len(code), used_lines + len(lines)
    try:
        lexer = get_lexer_by_name(lang, stripall=False)
    except ClassNotFound:
        return ""
    started = time.perf_counter()
    try:
        return highlight(code, lexer, _fmt)
    finally:
        _count.seconds = getattr(_count, "seconds", 0.0) + time.perf_counter() - started


def _callout(name: str):
    label, folded = CALLOUTS[name]

    def render(self, tokens, idx, options, env):
        tok = tokens[idx]
        if tok.nesting == 1:
            extra = tok.info.strip()[len(name):].strip()
            title = escape(f"{label}: {extra}" if extra else label)
            if folded:
                return f'<details class="callout {name}"><summary>{title}</summary>\n'
            return f'<div class="callout {name}"><span class="callout-label">{title}</span>\n'
        return "</details>\n" if folded else "</div>\n"
    return render


# ---------- figures ----------

# Part of every figure's key: change it when the renderer's output changes, and every figure is drawn again.
FIGURE_ENGINE = "tikzjax-1.0.5/svg-1"
_MARK_OPEN, _MARK_SEP, _MARK_CLOSE = "\ue000", "\ue002", "\ue001"     # private-use characters, stripped from input
_MARKS = re.compile("[\ue000-\ue002]")
_SLOT = re.compile('<div class="figure-slot">\ue000([0-9a-f]{64})\ue002(.*?)\ue001(<pre><code>.*?</code></pre>)</div>', re.S)


def figure_source(code: str) -> str:
    return code.replace("\r\n", "\n").replace("\r", "\n").strip("\n").rstrip()


def figure_key(source: str) -> str:
    return hashlib.sha256((FIGURE_ENGINE + "\n" + figure_source(source)).encode()).hexdigest()


def _is_figure(info: str) -> bool:
    return info.strip().split(maxsplit=1)[:1] == ["tikz"]


def _caption(info: str) -> str:
    parts = info.strip().split(maxsplit=1)
    return parts[1].strip()[:300] if len(parts) > 1 else ""


def _fence(self, tokens, idx, options, env):
    tok = tokens[idx]
    if not _is_figure(tok.info):
        return _default_fence(tokens, idx, options, env)
    src = figure_source(tok.content)
    cap = _md.renderInline(_caption(tok.info)) if _caption(tok.info) else ""      # may hold $maths$
    return (f'<div class="figure-slot">{_MARK_OPEN}{figure_key(src)}{_MARK_SEP}{cap}{_MARK_CLOSE}'
            f'<pre><code>{escape(src)}</code></pre></div>\n')


def figure_blocks(text: str | None) -> list[tuple[str, str]]:
    """Every ```tikz block in a note, in order: (source, caption)."""
    if not text or "tikz" not in text:
        return []
    out = []
    for tok in _md.parse(_MARKS.sub("", text)):
        if tok.type == "fence" and _is_figure(tok.info):
            out.append((figure_source(tok.content), _caption(tok.info)))
    return out


def _figure_rows(keys: list[str]) -> dict:
    """key → (width, height, error) for figures already drawn. Needs a request (the note pages and the preview)."""
    from flask import has_app_context
    if not keys or not has_app_context():
        return {}
    from sqlalchemy import select
    from app.db import get_db
    from app.models import Figure
    rows = get_db().execute(select(Figure.key, Figure.width, Figure.height, Figure.error).where(Figure.key.in_(keys)))
    return {k: (w, h, e) for k, w, h, e in rows}


def _fill_figures(html: str) -> str:
    keys = list(dict.fromkeys(_SLOT_KEY.findall(html)))
    rows = _figure_rows(keys)

    def one(m):
        key, caption, code = m.group(1), m.group(2), m.group(3)
        row = rows.get(key)
        source = f'<details class="figure-source"><summary>TikZ source</summary>{code}</details>'
        if row is None:
            return ('<div class="figure-box figure-pending"><strong>This figure isn\'t drawn yet.</strong> '
                    f'Save the note again to draw it.{source}</div>')
        w, h, err = row
        if err:
            return (f'<div class="figure-box figure-error"><strong>This figure couldn\'t be drawn.</strong> {escape(err)}'
                    f'{source}</div>')
        width, height = round(float(w) * 4 / 3), round(float(h) * 4 / 3)          # TeX points → CSS pixels
        alt = escape(unescape(_TAGS.sub("", caption)).strip()) or "Figure"   # caption is sanitized HTML; alt wants text
        cap = f"<figcaption>{caption}</figcaption>" if caption else ""
        return (f'<figure class="tikz-figure"><img src="/figures/{key}.svg" width="{width}" height="{height}" '
                f'alt="{alt}" loading="lazy" decoding="async">{cap}</figure>')
    return _SLOT.sub(one, html)


_SLOT_KEY = re.compile("\ue000([0-9a-f]{64})\ue002")
_TAGS = re.compile(r"<[^>]*>")


def _build() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": True, "highlight": _code})
    md.enable("table").enable("strikethrough")
    md.use(dollarmath_plugin, allow_labels=False, allow_space=True, allow_digits=False, double_inline=True,
           renderer=lambda content, opts: _math(content, opts.get("display_mode", False)))
    md.use(tasklists_plugin)
    for name in CALLOUTS:
        md.use(container_plugin, name=name, render=_callout(name))
    global _default_fence
    _default_fence = md.renderer.rules["fence"]
    md.add_render_rule("fence", _fence)
    return md


_default_fence = None
_md = _build()


def _render_uncached(text: str) -> str:
    _count.n = _count.code = _count.lines = 0
    _count.seconds = 0.0
    html = _md.render(text)
    return nh3.clean(html, tags=HTML_TAGS | MATH_TAGS, attributes=ATTRS, url_schemes={"http", "https", "mailto"},
                     strip_comments=True, link_rel="noopener noreferrer",
                     filter_style_properties={"text-align"})


# Rendered notes are kept for the next view, within a fixed size: an entry-count limit alone let a few large,
# different previews fill gigabytes. Only results up to CACHE_ENTRY characters are kept, CACHE_TOTAL in all.
CACHE_ENTRY, CACHE_TOTAL = 200_000, 4_000_000
_cache: "OrderedDict[str, str]" = OrderedDict()
_cache_size = 0
_cache_lock = threading.Lock()


def _render(text: str) -> str:
    global _cache_size
    with _cache_lock:
        if text in _cache:
            _cache.move_to_end(text)
            return _cache[text]
    html = _render_uncached(text)
    cost = len(text) + len(html)
    if cost <= CACHE_ENTRY:
        with _cache_lock:
            if text not in _cache:
                _cache[text] = html
                _cache_size += cost
                while _cache_size > CACHE_TOTAL:
                    old_text, old_html = _cache.popitem(last=False)
                    _cache_size -= len(old_text) + len(old_html)
    return html


def markdown(text: str | None) -> Markup:
    html = _render(_MARKS.sub("", text or ""))
    if _MARK_OPEN in html:
        html = _fill_figures(html)
    # Safe: built from nh3-sanitized HTML and our own escaped figure markup.
    return Markup(html)  # noqa: S704  # nosec B704
