"""Figures in notes (```tikz): drawing on save, the cache, limits, pruning, the SVG route, preview and Claude."""

import time
import re
from datetime import timedelta

import pytest
import requests
from sqlalchemy import func, select, update

from app import figures
from app.db import SessionLocal
from app.models import Figure, Note, NoteFigure, User
from app.render import figure_blocks, figure_key, markdown
from app.services import records as R
from tests.conftest import call
from tests.test_mcp import server, session_call, text, token_for, run  # noqa: F401, F811  (server is a fixture)

SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="150" height="75"><path d="M0 0L10 10"/></svg>'
PLOT = "\\begin{tikzpicture}\\draw (0,0) -- (1,1);\\end{tikzpicture}"


class FakeRenderer:
    """Stands in for the renderer service. Sources containing a marker answer like the real one would."""
    def __init__(self):
        self.calls = []

    def __call__(self, url, token, source):
        self.calls.append(source)
        if "\\bad" in source:
            return {"ok": False, "kind": "tex", "error": "Undefined control sequence (line 1: \\bad <evil>)"}
        if "\\slow" in source:
            return {"ok": False, "kind": "timeout", "error": "The figure took longer than 20 s."}
        if "\\down" in source:
            return {"ok": False, "kind": "unreachable", "error": "The figure renderer can't be reached."}
        return {"ok": True, "svg": SVG, "width": 150.0, "height": 75.0}


@pytest.fixture
def renderer(monkeypatch):
    fake = FakeRenderer()
    monkeypatch.setenv("FIGURE_RENDERER_URL", "http://renderer.test")
    monkeypatch.setenv("FIGURE_RENDERER_TOKEN", "x" * 40)
    monkeypatch.setenv("FIGURE_DAILY_LIMIT", "60")
    monkeypatch.setattr(figures, "_call_renderer", fake)
    return fake


def fig(src, caption=""):
    return f"```tikz {caption}".rstrip() + f"\n{src}\n```\n"


def user_of(c):
    s = SessionLocal()
    return s, s.get(User, c.uid)


def save_note(c, body, **kw):
    s, u = user_of(c)
    with s:
        [n] = R.save(s, u, "note", [R.NoteIn(title=kw.pop("title", "Taylor"), body=body, **kw)])
        return n


# ---------- finding figures in Markdown ----------

def test_blocks_are_found_in_order_anywhere_in_the_note():
    text_ = ("Intro\n\n" + fig("\\draw (0,0) circle (1);", "Unit circle") +
             "\n::: solution\n" + fig("\\draw (0,0) -- (2,0);") + ":::\n\n- item\n\n  ```tikz\n  \\draw (1,1);\n  ```\n\n"
             "```python\nprint('not a figure')\n```\n\n```tikzpicture\nnot a figure either\n```\n")
    blocks = figure_blocks(text_)
    assert [b[0] for b in blocks] == ["\\draw (0,0) circle (1);", "\\draw (0,0) -- (2,0);", "\\draw (1,1);"]
    assert blocks[0][1] == "Unit circle"
    assert figure_blocks("no figures here") == [] and figure_blocks(None) == []


def test_key_ignores_line_endings_and_trailing_space_but_not_content():
    assert figure_key("\\draw (0,0);\r\n") == figure_key("\n\\draw (0,0);   ")
    assert figure_key("\\draw (0,0);") != figure_key("\\draw (0,1);")
    assert re.fullmatch(r"[0-9a-f]{64}", figure_key("x"))


# ---------- showing figures ----------

def put(key, **row):
    with SessionLocal() as s:
        s.add(Figure(key=key, **row)); s.commit()


def test_a_drawn_figure_shows_as_an_image_with_caption(app):
    put(figure_key(PLOT), svg=SVG, width=150, height=75)
    with app.test_request_context():
        html = str(markdown(fig(PLOT, 'Taylor of $\\sin x$ "q" <b>x</b>')))
    key = figure_key(PLOT)
    assert f'<img src="/figures/{key}.svg" width="200" height="100"' in html       # 4/3 px per TeX point
    assert 'alt="Taylor of' in html and "<b>" not in html and "&lt;b&gt;" in html
    assert "&amp;lt;" not in html and "&amp;quot;" not in html                       # alt text escaped once
    assert "<figcaption>" in html and "<math" in html                                # $maths$ in the caption
    assert "TikZ source" not in html


def test_errors_and_missing_figures_explain_themselves(app):
    put(figure_key("\\bad"), error="Undefined control sequence <script>")
    with app.test_request_context():
        html = str(markdown(fig("\\bad") + fig("\\draw (5,5);")))
    assert "couldn't be drawn" in html and "&lt;script&gt;" in html and "<script>" not in html
    assert "isn't drawn yet" in html
    assert html.count("TikZ source") == 2 and "\\draw (5,5);" in html


def test_forged_markers_in_text_do_nothing(app):
    put("a" * 64, svg=SVG, width=1, height=1)
    with app.test_request_context():
        html = str(markdown('' + "a" * 64 + 'x <div class="figure-slot">'))
    assert "/figures/" not in html and "" not in html


# ---------- drawing on save ----------

def test_saving_a_note_draws_its_figures_once(make_user, renderer):
    c = make_user()
    n = save_note(c, "Intro\n\n" + fig(PLOT) + fig(PLOT))         # the same figure twice
    assert renderer.calls == [PLOT]
    assert n["figures"] == {"figures": 2, "drawn": 2, "problems": []}
    page = c.get(f"/notes/{n['id']}").get_data(as_text=True)
    assert page.count(f'src="/figures/{figure_key(PLOT)}.svg"') == 2
    save_note(c, fig(PLOT), title="Another note")                   # stored: no new drawing
    assert len(renderer.calls) == 1


def test_the_figure_route_serves_locked_down_svg(make_user, renderer, app):
    c = make_user()
    save_note(c, fig(PLOT))
    r = c.get(f"/figures/{figure_key(PLOT)}.svg")
    assert r.status_code == 200 and r.mimetype == "image/svg+xml"
    assert r.get_data(as_text=True) == SVG
    assert "sandbox" in r.headers["Content-Security-Policy"] and "default-src 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["Cache-Control"] == "private, max-age=31536000, immutable"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert c.get("/figures/" + "f" * 64 + ".svg").status_code == 404
    assert c.get("/figures/../../etc/passwd.svg").status_code == 404
    assert c.get("/figures/ABC.svg").status_code == 404
    assert app.test_client().get(f"/figures/{figure_key(PLOT)}.svg").status_code == 302      # signed out → login
    assert c.get("/notes").headers["Cache-Control"] == "no-store"                                # other pages unchanged
    assert "script-src 'self'" in c.get("/notes").headers["Content-Security-Policy"]


def test_tex_errors_are_stored_shown_and_not_retried(make_user, renderer):
    c = make_user()
    n = save_note(c, fig("\\draw (0,0);") + fig("\\bad"))
    assert n["figures"]["drawn"] == 1
    assert n["figures"]["problems"] == ["Figure 2: Undefined control sequence (line 1: \\bad <evil>)"]
    page = c.get(f"/notes/{n['id']}").get_data(as_text=True)
    assert "couldn't be drawn" in page and "&lt;evil&gt;" in page
    save_note(c, fig("\\bad"), title="again")
    assert renderer.calls.count("\\bad") == 1


def test_timeouts_are_stored_but_outages_are_not(make_user, renderer):
    c = make_user()
    n = save_note(c, fig("\\slow") + fig("\\down"))
    assert any("took longer" in p for p in n["figures"]["problems"])
    assert any("couldn't be drawn right now" in p for p in n["figures"]["problems"])
    with SessionLocal() as s:
        assert s.scalar(select(Figure.key).where(Figure.key == figure_key("\\down"))) is None
    save_note(c, fig("\\slow") + fig("\\down"), title="again")
    assert renderer.calls.count("\\slow") == 1 and renderer.calls.count("\\down") == 2


def test_daily_limit_per_user(make_user, renderer, monkeypatch):
    monkeypatch.setenv("FIGURE_DAILY_LIMIT", "2")
    a, b = make_user("a@uni.de"), make_user("b@uni.de")
    n = save_note(a, "".join(fig(f"\\draw ({i},0);") for i in range(3)))
    assert n["figures"]["drawn"] == 2 and "Daily limit reached (2" in n["figures"]["problems"][0]
    assert len(renderer.calls) == 2
    n2 = save_note(a, fig(f"\\draw ({0},0);"), title="cached figures don't count")
    assert n2["figures"]["drawn"] == 1 and len(renderer.calls) == 2
    assert save_note(b, fig("\\draw (9,9);"))["figures"]["drawn"] == 1      # someone else's limit is their own
    with SessionLocal() as s:                                                  # a day later the limit is fresh
        s.execute(update(Figure).values(created_at=func.now() - timedelta(days=2))); s.commit()
    assert save_note(a, fig("\\draw (2,0);"), title="tomorrow")["figures"]["drawn"] == 1


def test_limits_per_note_and_per_figure(make_user, renderer, monkeypatch):
    monkeypatch.setattr(figures, "MAX_PER_NOTE", 2)
    c = make_user()
    n = save_note(c, "".join(fig(f"\\draw ({i},0);") for i in range(3)))
    assert n["figures"]["figures"] == 2 and "Only the first 2 figures" in n["figures"]["problems"][0]
    long = "\\draw (0,0);" + "%" * 20_001
    n = save_note(c, fig(long), title="long")
    assert long not in renderer.calls and "longer than 20000" in n["figures"]["problems"][0]


def test_without_a_renderer_notes_still_save(make_user, monkeypatch):
    monkeypatch.delenv("FIGURE_RENDERER_URL", raising=False)
    monkeypatch.delenv("FIGURE_RENDERER_TOKEN", raising=False)
    called = []
    monkeypatch.setattr(figures, "_call_renderer", lambda *a: called.append(a))
    c = make_user()
    n = save_note(c, fig(PLOT))
    assert called == [] and "isn't set up" in n["figures"]["problems"][0]
    assert "isn't drawn yet" in c.get(f"/notes/{n['id']}").get_data(as_text=True)


def test_a_failing_draw_never_undoes_the_save(make_user, renderer, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("database hiccup")
    monkeypatch.setattr(figures, "ensure", boom)
    c = make_user()
    n = save_note(c, fig(PLOT))
    assert "Save the note again" in n["figures"]["problems"][0]
    with SessionLocal() as s:
        assert s.get(Note, n["id"]) is not None


def test_saving_without_a_body_leaves_figures_alone(make_user, renderer, monkeypatch):
    c = make_user()
    n = save_note(c, fig(PLOT))
    seen = []
    monkeypatch.setattr(figures, "ensure", lambda *a, **k: seen.append(a))
    s, u = user_of(c)
    with s:
        [out] = R.save(s, u, "note", [R.NoteIn(id=n["id"], title="Renamed")])
    assert seen == [] and "figures" not in out


# ---------- the website editor ----------

def test_website_editor_saves_and_previews_figures(make_user, renderer):
    c = make_user()
    page = c.get("/notes/new").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    r = c.post("/notes/new", data={"csrf_token": token, "title": "Plots", "kind": "lecture", "status": "draft",
                                   "parent": "", "body": fig(PLOT)})
    assert r.status_code == 302
    assert f"/figures/{figure_key(PLOT)}.svg" in c.get(r.headers["Location"]).get_data(as_text=True)

    r = call(c, "POST", "/api/notes/preview", {"body": fig("\\draw (3,3);") + fig("\\bad")})
    data = r.get_json()
    assert r.status_code == 200
    assert f"/figures/{figure_key(chr(92) + 'draw (3,3);')}.svg" in data["html"]
    assert data["figures"]["problems"] == ["Figure 2: Undefined control sequence (line 1: \\bad <evil>)"]
    assert call(c, "POST", "/api/notes/preview", {"body": "plain"}).get_json()["figures"] is None
    assert call(c, "POST", "/api/notes/preview", {"body": fig(PLOT)}, csrf=False).status_code in (400, 403)


def test_preview_still_works_when_drawing_fails(make_user, renderer, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("database hiccup")
    monkeypatch.setattr(figures, "ensure", boom)
    c = make_user()
    data = call(c, "POST", "/api/notes/preview", {"body": "Hello\n\n" + fig(PLOT)}).get_json()
    assert "Hello" in data["html"] and "Try the preview again" in data["figures"]["problems"][0]


# ---------- links and pruning ----------

def test_unused_figures_are_pruned_after_a_day(make_user, renderer):
    c = make_user()
    n = save_note(c, fig("\\draw (0,0);"))
    old_key = figure_key("\\draw (0,0);")
    s, u = user_of(c)
    with s:
        R.save(s, u, "note", [R.NoteIn(id=n["id"], body=fig("\\draw (1,1);"))])   # the figure changed
        assert s.scalars(select(NoteFigure.figure_key)).all() == [figure_key("\\draw (1,1);")]
        assert s.get(Figure, old_key) is not None                                  # kept for a day (undo, previews)
        s.execute(update(Figure).values(created_at=func.now() - timedelta(days=2))); s.commit()
    save_note(c, "no figures", title="any save prunes")
    with SessionLocal() as s:
        assert s.get(Figure, old_key) is None
        assert s.get(Figure, figure_key("\\draw (1,1);")) is not None             # still used
    s, u = user_of(c)
    with s:
        R.delete(s, u, "note", [n["id"]])
        assert s.scalar(select(func.count()).select_from(NoteFigure)) == 0


def test_a_figure_shared_by_two_users_survives_one_deleting_it(make_user, renderer):
    a, b = make_user("a@uni.de"), make_user("b@uni.de")
    na, nb = save_note(a, fig(PLOT)), save_note(b, fig(PLOT))
    assert len(renderer.calls) == 1
    s, u = user_of(a)
    with s:
        R.delete(s, u, "note", [na["id"]])
        s.execute(update(Figure).values(created_at=func.now() - timedelta(days=2))); s.commit()
    save_note(a, "prune now", title="x")
    assert f"/figures/{figure_key(PLOT)}.svg" in b.get(f"/notes/{nb['id']}").get_data(as_text=True)
    assert b.get(f"/figures/{figure_key(PLOT)}.svg").status_code == 200


# ---------- talking to the renderer ----------

class Resp:
    def __init__(self, status, data=None, raw=None):
        self.status_code, self._data, self._raw = status, data, raw

    def json(self):
        if self._raw is not None:
            raise ValueError("bad json")
        return self._data


@pytest.mark.parametrize("resp, kind", [
    (Resp(200, {"ok": True, "svg": SVG, "width": 10, "height": 5}), None),
    (Resp(200, {"ok": False, "kind": "tex", "error": "x" * 999}), "tex"),
    (Resp(200, {"ok": False, "kind": "something-new", "error": "?"}), "unreachable"),
    (Resp(200, {"ok": True, "svg": "<html>", "width": 10, "height": 5}), "unreachable"),
    (Resp(200, {"ok": True, "svg": SVG, "width": 1e9, "height": 5}), "unreachable"),
    (Resp(200, {"ok": True, "svg": SVG, "width": "10", "height": 5}), "unreachable"),
    (Resp(200, raw="<html>"), "unreachable"),
    (Resp(401, {}), "unreachable"),
    (Resp(503, {}), "busy"),
])
def test_renderer_answers_are_checked(monkeypatch, resp, kind):
    sent = {}

    def post(url, json, headers, timeout):
        sent.update(url=url, json=json, headers=headers, timeout=timeout)
        return resp
    monkeypatch.setattr(requests, "post", post)
    out = figures._call_renderer("http://r.test", "tok", "\\draw;")
    assert sent["url"] == "http://r.test/render" and sent["headers"]["Authorization"] == "Bearer tok"
    assert sent["json"] == {"source": "\\draw;"}
    assert (out["ok"] if kind is None else out["kind"] == kind)
    assert len(out.get("error") or "") <= 380


def test_unreachable_renderer(monkeypatch):
    def post(*a, **k):
        raise requests.ConnectionError("refused")
    monkeypatch.setattr(requests, "post", post)
    assert figures._call_renderer("http://r.test", "t", "x")["kind"] == "unreachable"


# ---------- Claude ----------

def test_claude_gets_figure_problems_back(server, make_user, renderer):  # noqa: F811
    base, flask_app = server
    token = token_for(flask_app, make_user())
    r, = run(lambda: session_call(base, token, [
        ("save_notes", {"items": [{"title": "Taylor", "kind": "lecture", "body": fig(PLOT) + fig("\\bad")}]})]))
    [saved] = text(r)
    assert saved["figures"]["drawn"] == 1
    assert saved["figures"]["problems"][0].startswith("Figure 2: Undefined control sequence")


# ---------- a slow renderer can't take the site down ----------

def _slow_renderer(delay):
    import json as _json
    import threading as _t
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Slow(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            time.sleep(delay)
            body = _json.dumps({"ok": False, "kind": "timeout", "error": "took too long"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    _t.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _client_like(c):
    other = c.application.test_client()
    other.set_cookie("pomodoro", c.get_cookie("pomodoro").value)
    other.csrf = c.csrf
    return other


def test_drawing_doesnt_hold_database_connections(make_user, monkeypatch):
    """Five saves waiting on TeX used to hold all five pooled connections; everyone else's pages then waited."""
    import threading as _t
    srv = _slow_renderer(3)
    monkeypatch.setenv("FIGURE_RENDERER_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("FIGURE_RENDERER_TOKEN", "x" * 40)
    users = [make_user(f"slow{i}@uni.de") for i in range(5)]
    victim = make_user("victim@uni.de")
    threads = [_t.Thread(target=lambda c=c, i=i: call(_client_like(c), "POST", "/api/notes/preview",
                                                       json={"body": f"```tikz\n\\draw (0,0) -- ({i},1);\n```"}))
               for i, c in enumerate(users)]
    [t.start() for t in threads]
    time.sleep(0.8)
    t0 = time.time()
    assert victim.get("/api/changes").status_code == 200
    waited = time.time() - t0
    [t.join() for t in threads]
    srv.shutdown()
    assert waited < 1.5, f"another user's request waited {waited:.1f} s"


def test_one_drawing_per_user_at_a_time(make_user, monkeypatch):
    import threading as _t
    srv = _slow_renderer(2)
    monkeypatch.setenv("FIGURE_RENDERER_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("FIGURE_RENDERER_TOKEN", "x" * 40)
    c = make_user()
    answers = []

    def preview(i):
        r = call(_client_like(c), "POST", "/api/notes/preview", json={"body": f"```tikz\n\\draw (0,0) -- ({i},2);\n```"})
        answers.append(r.get_json()["figures"]["problems"])

    threads = [_t.Thread(target=preview, args=(i,)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    srv.shutdown()
    busy = [p for p in answers if any("still being drawn" in x for x in p)]
    assert len(busy) >= 2 and len(answers) == 4          # parallel saves don't each draw (and count) separately
