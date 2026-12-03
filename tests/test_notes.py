"""Notes v2: rendering (maths, code, solutions), the website editor, plans and storage limits."""

import re

import pytest
from sqlalchemy import select, update

from app import plans
from app.db import SessionLocal
from app.models import Note, User
from app.render import markdown
from app.services import records as R
from tests.test_auth import join, make_invite
from tests.conftest import call, sign_in


def form_csrf(c, path):
    return re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).get_data(as_text=True)).group(1)


def course_for(c, name="Numerical ODEs"):
    with SessionLocal() as s:
        u = s.get(User, c.uid)
        [x] = R.save(s, u, "course", [R.CourseIn(name=name)])
        return x["id"]


def new_note(c, **fields):
    data = {"title": "L3 Runge–Kutta", "kind": "lecture", "status": "draft", "body": "", "parent": "", **fields}
    return c.post("/notes/new", data={"csrf_token": form_csrf(c, "/notes/new"), **data})


# ---------- rendering ----------

def test_maths_code_and_solutions_render():
    html = str(markdown(r"""Inline $k_i = f(t + c_i h)$.

$$\begin{aligned} y' &= \lambda y \\ y(0) &= 1 \end{aligned}$$

```python
def step(y, h):  # one step
    return y + h
```

::: solution Exercise 1a
It is $A$-stable.
:::

::: theorem
Dahlquist.
:::
"""))
    assert '<math xmlns="http://www.w3.org/1998/Math/MathML" display="inline">' in html
    assert 'display="block"' in html and "<mtable" in html
    assert '<span class="k">def</span>' in html and '<span class="c1"># one step</span>' in html
    assert '<details class="callout solution"><summary>Solution: Exercise 1a</summary>' in html
    assert '<div class="callout theorem"><span class="callout-label">Theorem</span>' in html


@pytest.mark.parametrize("evil", [
    "<script>alert(1)</script>",
    "[x](javascript:alert(1))",
    r"$\text{<img src=x onerror=alert(1)>}$",
    r"$\href{javascript:alert(1)}{x}$",
    r"$\text{</math><script>alert(1)</script>}$",
    "::: solution <img src=x onerror=alert(1)>\nx\n:::",
    "```<img src=x onerror=alert(1)>\ncode\n```",
    '<a href="x" onclick="alert(1)">x</a>',
    "![x](javascript:alert(1))",
])
def test_rendering_is_safe(evil):
    html = str(markdown(evil))
    assert "<script" not in html and "<img src=x" not in html
    assert not re.search(r"<[a-z][^>]*\son\w+\s*=", html, re.I)           # no event handler on any real tag
    assert 'href="javascript' not in html and 'src="javascript' not in html


def test_operators_and_function_names_are_spaced_like_tex():
    html = str(markdown(r"$\cos\theta \pm i \sin\theta$ and $a \setminus b$"))
    assert "<mo>±</mo>" in html and "<mi>±</mi>" not in html          # ± is an operator, so it gets space
    assert "<mo>∖</mo>" in html
    # sin θ gets TeX's thin space; sin(x) and the script of sin² don't
    assert re.search(r"<mi>cos</mi><mspace width=\"0.1667em\"></mspace><mi>θ</mi>", html)
    html = str(markdown(r"$\sin(x) + \sin^2 x + \det(A) + \det B$"))
    assert "<mi>sin</mi><mo" in html
    assert re.search(r"<msup><mi>sin</mi><mn>2</mn></msup><mspace", html)
    assert re.search(r'<mo[^>]*lspace="0"[^>]*>det</mo><mo[^>]*>\(', html)
    assert re.search(r'det</mo><mspace width="0.1667em"></mspace><mi>B</mi>', html)


def test_display_limits_go_under_inline_ones_stay_as_scripts():
    assert "<munder><mo" in str(markdown(r"$$\lim_{n\to\infty} a_n$$"))
    assert "<munder>" not in str(markdown(r"$\lim_{n\to\infty} a_n$"))


def test_bad_formula_shows_source_instead_of_failing():
    html = str(markdown(r"$\frac{1}{$ and text"))
    assert "text" in html


# ---------- editor ----------

def test_write_view_edit_delete(make_user):
    c = make_user()
    cid = course_for(c)
    r = new_note(c, parent=f"c:{cid}", kind="exercise", number="3", body="# Sheet\n\n$x^2$\n\n::: solution\n42\n:::")
    assert r.status_code == 302
    nid = r.headers["Location"].rsplit("/", 1)[1]
    page = c.get(f"/notes/{nid}").get_data(as_text=True)
    assert "<math" in page and "Exercise sheet" in page and "Edit" in page
    assert "sheet" in c.get(f"/study/courses/{cid}").get_data(as_text=True)

    edit = c.get(f"/notes/{nid}/edit").get_data(as_text=True)
    version = re.search(r'name="version" value="([^"]+)"', edit).group(1)
    token = re.search(r'name="csrf_token" value="([^"]+)"', edit).group(1)
    r = c.post(f"/notes/{nid}/edit", data={"csrf_token": token, "version": version, "title": "Sheet 3", "kind": "exercise",
                                            "status": "reviewed", "parent": f"c:{cid}", "body": "changed"})
    assert r.status_code == 302
    with SessionLocal() as s:
        n = s.get(Note, nid)
        assert n.title == "Sheet 3" and n.body == "changed" and n.status == "reviewed" and str(n.course_id) == cid

    token = form_csrf(c, f"/notes/{nid}/delete")
    assert c.post(f"/notes/{nid}/delete").status_code == 400                   # CSRF needed
    r = c.post(f"/notes/{nid}/delete", data={"csrf_token": token})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/study/courses/{cid}")
    assert c.get(f"/notes/{nid}").status_code == 404


def test_edit_conflict_with_claude_keeps_my_text(make_user):
    c = make_user()
    nid = new_note(c, body="v1").headers["Location"].rsplit("/", 1)[1]
    edit = c.get(f"/notes/{nid}/edit").get_data(as_text=True)
    version = re.search(r'name="version" value="([^"]+)"', edit).group(1)
    token = re.search(r'name="csrf_token" value="([^"]+)"', edit).group(1)
    with SessionLocal() as s:                                                   # Claude edits meanwhile
        R.save(s, s.get(User, c.uid), "note", [R.NoteIn(id=nid, body="Claude's version")])
    mine = {"csrf_token": token, "version": version, "title": "L3", "kind": "lecture", "status": "draft", "parent": "",
            "body": "my careful edit"}
    r = c.post(f"/notes/{nid}/edit", data=mine)
    assert r.status_code == 409 and "my careful edit" in r.get_data(as_text=True)
    with SessionLocal() as s:
        assert s.get(Note, nid).body == "Claude's version"
    r = c.post(f"/notes/{nid}/edit", data={**mine, "force": "1"})
    assert r.status_code == 302
    with SessionLocal() as s:
        assert s.get(Note, nid).body == "my careful edit"


def test_errors_keep_the_text(make_user):
    c = make_user()
    r = new_note(c, title="", body="keep me")
    assert r.status_code == 400 and "keep me" in r.get_data(as_text=True)
    r = new_note(c, source_url="javascript:alert(1)", body="keep me too")
    assert r.status_code == 400 and "Source link" in r.get_data(as_text=True)


def test_other_users_notes_are_invisible(make_user):
    a, b = make_user("a@uni.de"), make_user("b@uni.de")
    nid = new_note(a, title="A's secret", body="hidden words").headers["Location"].rsplit("/", 1)[1]
    for path in (f"/notes/{nid}", f"/notes/{nid}/edit", f"/notes/{nid}/delete"):
        assert b.get(path).status_code == 404
    token = form_csrf(b, "/notes/new")
    assert b.post(f"/notes/{nid}/edit", data={"csrf_token": token, "title": "x", "body": "x", "force": "1"}).status_code == 404
    assert b.post(f"/notes/{nid}/delete", data={"csrf_token": token}).status_code == 404
    acid = course_for(a, "A's course")
    assert new_note(b, parent=f"c:{acid}").status_code == 400                   # can't file a note under A's course
    assert "A&#39;s secret" not in b.get("/notes?q=hidden").get_data(as_text=True)
    assert "A&#39;s secret" in a.get("/notes?q=hidden").get_data(as_text=True)


def test_preview_api(make_user, client):
    c = make_user()
    r = c.post("/api/notes/preview", json={"body": "$x$ <script>"}, headers={"X-CSRFToken": c.csrf})
    assert r.status_code == 200 and "<math" in r.get_json()["html"] and "<script" not in r.get_json()["html"]
    assert c.post("/api/notes/preview", json={"body": "x"}).status_code == 400          # CSRF
    assert client.post("/api/notes/preview", json={"body": "x"}).status_code in (400, 401)


def test_long_note_fits(make_user):
    c = make_user()
    body = ("Paragraph with $\\int_0^1 x\\,dx$ maths. " * 3500)[:150_000]
    r = new_note(c, body=body)
    assert r.status_code == 302


# ---------- plans ----------

def test_invite_plan_becomes_user_plan(client, google, make_user):
    with SessionLocal() as s:
        from app import invites
        code, _ = invites.create(s, "plus friend", 14, None, plan="plus")
        s.commit()
    sign_in(client, google, sub="sub-p", email="p@uni.de")
    join(client, code)
    with SessionLocal() as s:
        assert s.scalar(select(User.plan).where(User.email == "p@uni.de")) == "plus"
    code2, _ = make_invite()
    make_user("x@uni.de")
    with SessionLocal() as s:
        assert s.scalar(select(User.plan).where(User.email == "x@uni.de")) == "basic"


def test_admin_sets_plans(make_user):
    admin, friend = make_user("admin@uni.de"), make_user("f@uni.de")
    with SessionLocal() as s:
        s.execute(update(User).where(User.email == "admin@uni.de").values(is_admin=True))
        s.commit()
    page = admin.get("/admin/invites").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    r = admin.post("/admin/invites", data={"csrf_token": token, "note": "Ali", "days": "7", "plan": "plus"})
    assert "Plus" in r.get_data(as_text=True)
    r = admin.post(f"/admin/users/{friend.uid}/plan", data={"csrf_token": token, "plan": "plus"})
    assert r.status_code == 302
    with SessionLocal() as s:
        assert s.get(User, friend.uid).plan == "plus"
    assert admin.post(f"/admin/users/{friend.uid}/plan", data={"csrf_token": token, "plan": "gold"}).status_code == 400
    ftoken = form_csrf(friend, "/notes/new")
    assert friend.post(f"/admin/users/{friend.uid}/plan", data={"csrf_token": ftoken, "plan": "plus"}).status_code == 404


def test_storage_limit(make_user, monkeypatch):
    monkeypatch.setattr(plans, "MB", 100)                 # Basic = 20 "MB" = 2,000 bytes for this test
    c = make_user()
    assert new_note(c, body="x" * 1500).status_code == 302
    r = new_note(c, body="y" * 1500)
    assert r.status_code == 400 and "Storage is full" in r.get_data(as_text=True)
    with SessionLocal() as s:
        u = s.get(User, c.uid)
        assert s.scalar(select(Note.id).where(Note.user_id == u.id, Note.body.like("y%"))) is None
        nid = s.scalar(select(Note.id).where(Note.user_id == u.id))
        R.save(s, u, "note", [R.NoteIn(id=nid, body="short")])        # shrinking always works, even when full
        u.plan = "plus"; s.commit()
    assert new_note(c, body="y" * 1500).status_code == 302              # Plus has more room
    assert "Plus plan" in c.get("/settings").get_data(as_text=True)


# ---------- rendering can't be used to tie up the server ----------

HOSTILE = ["ab ", " ", '"a', "'", "(", "{", "\\", "/*", "#", "<", "$", "%", "-", "`", "=", "a = \"b\\\" ' ( [ { /* # % ;"]


SLOW_LEXERS = {"java"}       # ~0.4 s on 6 KB of bare words; the time budget per note covers it


def _lexer_names():
    from pygments.lexers import get_lexer_by_name
    from app.render import HIGHLIGHT
    seen = {}
    for name in sorted(HIGHLIGHT):
        seen.setdefault(type(get_lexer_by_name(name)), name)             # one name per lexer
    return sorted(seen.values())


@pytest.mark.parametrize("lang", _lexer_names())
def test_highlighting_stays_fast_on_hostile_code(lang):
    """Some Pygments lexers are quadratic: within the size limits every allowed language must stay quick, both
    for long lines and for many short lines. A note holds at most ~7 blocks' worth, so 0.15 s a block keeps a
    whole note around a second (and app.render stops highlighting after HIGHLIGHT_SECONDS anyway)."""
    import time
    from app.render import MAX_HIGHLIGHT_BLOCK, MAX_HIGHLIGHT_LINE, MAX_HIGHLIGHT_LINES, _code, _count
    worst = (0.0, "")
    for unit in HOSTILE:
        line = (unit * (MAX_HIGHLIGHT_LINE // len(unit) + 1))[:MAX_HIGHLIGHT_LINE]
        long_lines = "\n".join([line] * (MAX_HIGHLIGHT_BLOCK // (MAX_HIGHLIGHT_LINE + 1)))
        short_lines = "\n".join([unit.strip() or "a"] * MAX_HIGHLIGHT_LINES)[:MAX_HIGHLIGHT_BLOCK]
        for shape, block in (("long lines", long_lines), ("short lines", short_lines)):
            _count.code = _count.lines = 0
            _count.seconds = 0.0
            t = time.perf_counter()
            _code(block, lang, None)
            worst = max(worst, (time.perf_counter() - t, f"{shape} of {unit!r}"))
    assert worst[0] < (0.6 if lang in SLOW_LEXERS else 0.15), f"{lang}: {worst[0]:.2f} s a block ({worst[1]})"


def test_a_whole_note_of_hostile_code_previews_quickly(client):
    """The reviewer's case: five C# blocks of 3,000 one-letter lines took 32 s to preview."""
    import time
    body = ("```cs\n" + "\n".join(["a"] * 2999) + "\n```\n") * 5
    body += ("```ruby\n" + "\n".join(['a = (b + c) * "x" // y'] * 250) + "\n```\n") * 8
    body += ("```java\n" + ("ab " * 99 + "\n") * 19 + "```\n") * 5
    t = time.perf_counter()
    html = str(markdown(body))
    assert time.perf_counter() - t < 2 and "<pre><code" in html


def test_slow_languages_and_huge_blocks_are_shown_as_plain_code():
    import time
    t = time.perf_counter()
    html = str(markdown("```autoit\n" + " " * 20_000 + "x\n```\n\n```python\n" + "x = 1  # " + "a" * 400 + "\n```"))
    assert time.perf_counter() - t < 1 and '<span class="' not in html and "<pre><code" in html


def test_highlighting_has_a_budget_per_note():
    block = "```python\n" + "\n".join(["x = 1"] * 250) + "\n```\n\n"
    html = str(markdown(block * 10))
    assert html.count('<span class="n">x</span>') == 8 * 250               # the first 2,000 lines only
    long_block = "```python\n" + "\n".join(["x = 1"] * 400) + "\n```"
    assert '<span class="' not in str(markdown(long_block))                 # over 300 lines: plain


def test_maths_past_the_limit_is_plain_text():
    from app.render import MAX_FORMULAS
    text = "$x$ " * (MAX_FORMULAS + 2000)
    html = str(markdown(text))
    assert html.count("<math") == MAX_FORMULAS and "math-error" not in html
    assert len(html) < 2_000 * 10 + MAX_FORMULAS * 300                       # no markup per extra formula


def test_render_cache_is_bounded_by_size():
    from app import render
    for i in range(40):
        markdown(f"note {i} " + "𝔸" * 150_000)                         # each too big to keep
        markdown(f"small {i} " + "word " * 2_000)
    assert render._cache_size <= render.CACHE_TOTAL
    assert all(len(k) + len(v) <= render.CACHE_ENTRY for k, v in render._cache.items())


def test_storage_counts_everything_and_stops_new_content_when_full(make_user, monkeypatch):
    """Papers, courses and session notes used to be unlimited; only notes and log entries counted."""
    from app.services.common import Invalid
    c = make_user()
    with SessionLocal() as s:
        u = s.get(User, c.uid)
        before = plans.text_bytes(s, u)
        R.save(s, u, "paper", [R.KINDS["paper"].schema(title="Big", summary="x" * 40_000)])
        assert plans.text_bytes(s, u) >= before + 40_000                      # papers count now
        monkeypatch.setitem(plans.PLANS, "basic", plans.Plan("basic", "Basic", text_mb=0, files_mb=0))
        with pytest.raises(Invalid, match="Storage is full"):
            R.save(s, u, "course", [R.CourseIn(name="One more")])
    r = call(c, "POST", "/api/sessions", json={"title": "Over the limit"})
    assert r.status_code == 400 and "Storage is full" in r.get_json()["error"]


def test_topic_weak_points_count_against_storage_and_stay_bounded(make_user, monkeypatch):
    """The reviewer's bypass: review_topic appended 2 KB per call to weak_points, past a full quota, unbounded."""
    from app.services.common import Invalid
    c = make_user()
    with SessionLocal() as s:
        u = s.get(User, c.uid)
        course = R.save(s, u, "course", [R.CourseIn(name="Analysis")])[0]
        topic = R.save(s, u, "topic", [R.KINDS["topic"].schema(name="Limits", course_id=course["id"])])[0]
        for i in range(30):
            R.review_topic(s, u, topic["id"], 2, weak_point=f"{i} " + "w" * 1_900)
        kept = s.scalar(select(R.Topic.weak_points).where(R.Topic.user_id == u.id, R.Topic.id == topic["id"]))
        assert len(kept) <= R.MAX_WEAK_POINTS and kept.startswith("- ") and kept.endswith("w")
        assert "- " + R.today(u).isoformat() + ": 29 " in kept
        monkeypatch.setitem(plans.PLANS, "basic", plans.Plan("basic", "Basic", text_mb=0, files_mb=0))
        with pytest.raises(Invalid, match="Storage is full"):
            R.review_topic(s, u, topic["id"], 3, weak_point="one more")
        R.review_topic(s, u, topic["id"], 3)                                   # a bare result still records


def test_a_session_holds_a_bounded_number_of_intervals(make_user, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.services import sessions as S
    monkeypatch.setattr(S, "MAX_INTERVALS", 3)
    c = make_user()
    sid = call(c, "POST", "/api/sessions", json={"title": "Focus"}).get_json()["id"]
    t = datetime.now(timezone.utc) - timedelta(hours=1)
    codes = [call(c, "POST", f"/api/sessions/{sid}/intervals",
                  json={"kind": "focus", "started_at": (t + timedelta(minutes=i)).isoformat(),
                        "ended_at": (t + timedelta(minutes=i, seconds=30)).isoformat(), "completed": True}).status_code
             for i in range(4)]
    assert codes == [201, 201, 201, 400]
