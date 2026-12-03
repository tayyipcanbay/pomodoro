"""Pages: login, ownership, curriculum maths, Markdown safety, settings."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.db import SessionLocal
from app.models import (Course, Deadline, Milestone, Note, Paper, Profile, Project, ProjectPaper, Requirement, Term,
                        Topic, User)
from app.services import overview as O
from tests.conftest import csrf_from


@pytest.fixture
def me(make_user):
    return make_user("me@uni.de")


def seed(uid):
    with SessionLocal() as db:
        prof = db.get(Profile, uid) or Profile(user_id=uid)
        prof.institution, prof.programme, prof.total_credits, prof.gpa_target = "TUHH", "MSc CS", 120, Decimal("2.5")
        db.add(prof)
        math = Requirement(user_id=uid, name="Spec III – Math", required_credits=18)
        cse = Requirement(user_id=uid, name="Spec I – CSE", required_credits=18)
        db.add_all([math, cse]); db.flush()
        db.add_all([
            Course(user_id=uid, requirement_id=cse.id, name="Algorithms", credits=6, status="passed", grade=Decimal("1.7")),
            Course(user_id=uid, requirement_id=cse.id, name="Databases", credits=6, status="passed", grade=Decimal("3.0")),
            Course(user_id=uid, requirement_id=cse.id, name="Auflage", credits=6, status="passed", grade=Decimal("4.0"), counts_for_gpa=False),
            Course(user_id=uid, name="Pass/fail seminar", credits=2, status="passed"),
        ])
        ode = Course(user_id=uid, requirement_id=math.id, name="Numerical ODEs", credits=6, status="active",
                     exam_date=date.today() + timedelta(days=10), exam_type="written")
        db.add(ode); db.flush()
        db.add_all([
            Topic(user_id=uid, course_id=ode.id, name="Runge–Kutta", mastery=2, next_review=date.today()),
            Topic(user_id=uid, course_id=ode.id, name="Stiffness", mastery=0),
            Note(user_id=uid, course_id=ode.id, title="L1", body="# Hi\n\n<script>alert(1)</script>\n\n[bad](javascript:alert(1)) [ok](https://tuhh.de)\n\n| a | b |\n|---|---|\n| 1 | 2 |"),
            Deadline(user_id=uid, course_id=ode.id, title="Exam", type="exam", due_on=date.today() + timedelta(days=10)),
        ])
        proj = Project(user_id=uid, title="Planted k-SAT", links=[{"label": "repo", "url": "https://github.com/x"}, {"label": "evil", "url": "javascript:alert(1)"}])
        db.add(proj); db.flush()
        db.add_all([Milestone(user_id=uid, project_id=proj.id, title="Lit review", status="done", position=1),
                    Milestone(user_id=uid, project_id=proj.id, title="Experiments", status="in_progress", position=2)])
        paper = Paper(user_id=uid, title="Random k-SAT", authors="Achlioptas", year=2005, status="reading")
        db.add(paper); db.flush()
        db.add(ProjectPaper(user_id=uid, project_id=proj.id, paper_id=paper.id, why_relevant="thresholds"))
        db.commit()
        return {"course": str(ode.id), "project": str(proj.id), "note": db.query(Note).one().id}


def test_pages_need_login(client):
    for path in ("/study", "/research", "/research/papers", "/log", "/settings"):
        r = client.get(path)
        assert r.status_code == 302 and r.headers["Location"].startswith("/login")


def test_all_pages_render(me):
    ids = seed(me.uid)
    for path in ("/", "/study", "/research", "/research/papers", "/research/papers?status=reading", "/log", "/settings",
                 f"/study/courses/{ids['course']}", f"/research/projects/{ids['project']}", f"/notes/{ids['note']}"):
        r = me.get(path)
        assert r.status_code == 200, path
        assert r.headers["Cache-Control"] == "no-store"
    study = me.get("/study").get_data(as_text=True)                # "Ongoing" is the first view
    assert "Numerical ODEs" in study and "1 to review" in study
    for view in ("tree", "blocks"):
        page = me.get(f"/study?view={view}").get_data(as_text=True)
        assert "Spec III – Math" in page and "Numerical ODEs" in page, view
    assert "Numerical ODEs" in me.get("/study?view=terms").get_data(as_text=True)
    proj = me.get(f"/research/projects/{ids['project']}").get_data(as_text=True)
    assert "Lit review" in proj                                    # roadmap is the first tab
    exp = me.get(f"/research/projects/{ids['project']}?tab=papers").get_data(as_text=True)
    assert "thresholds" in exp and 'aria-current="page">Papers' in exp
    assert "javascript:" not in proj                       # unsafe link dropped


def test_markdown_is_safe(me):
    ids = seed(me.uid)
    html = me.get(f"/notes/{ids['note']}").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    assert 'href="javascript:' not in html and 'href="https://tuhh.de"' in html
    assert "<table>" in html


def test_other_users_rows_are_404(me, make_user):
    ids = seed(me.uid)
    other = make_user("other@uni.de")
    for path in (f"/study/courses/{ids['course']}", f"/research/projects/{ids['project']}", f"/notes/{ids['note']}",
                 "/study/courses/not-a-uuid"):
        assert other.get(path).status_code == 404
    assert "Numerical ODEs" not in other.get("/study").get_data(as_text=True)


def test_curriculum_and_gpa(me):
    seed(me.uid)
    with SessionLocal() as db:
        cur = O.curriculum(db, db.get(User, me.uid))
    cse = next(r for r in cur["requirements"] if r["name"] == "Spec I – CSE")
    math = next(r for r in cur["requirements"] if r["name"] == "Spec III – Math")
    assert (cse["done"], cse["left"]) == (18.0, 0.0)
    assert (math["done"], math["in_progress"], math["left"]) == (0.0, 6.0, 12.0)
    assert cur["totals"]["done"] == 20.0 and cur["totals"]["left"] == 94.0
    # (1.7*6 + 3.0*6) / 12 = 2.35; the Auflage and the ungraded seminar don't count
    assert cur["gpa"] == {"value": 2.35, "credits": 12.0}
    assert [c["name"] for c in cur["unassigned"]] == ["Pass/fail seminar"]


def test_settings_save_and_validate(me):
    page = me.get("/settings").get_data(as_text=True)
    tok = csrf_from(page)
    r = me.post("/settings", data={"csrf_token": tok, "institution": "TUHH", "programme": "MSc", "total_credits": "120",
                                   "gpa_target": "2,5", "passing_grade": "4.0", "grade_scale": "de_1_5",
                                   "timezone": "Europe/Berlin", "context": "Max 3 attempts."})
    assert r.status_code == 302
    with SessionLocal() as db:
        p = db.get(Profile, me.uid)
        assert (p.institution, float(p.total_credits), float(p.gpa_target), p.context) == ("TUHH", 120.0, 2.5, "Max 3 attempts.")
    bad = me.post("/settings", data={"csrf_token": tok, "timezone": "Nowhere/Land", "grade_scale": "de_1_5"})
    assert bad.status_code == 200 and b"Pick a timezone" in bad.data
    bad = me.post("/settings", data={"csrf_token": tok, "timezone": "Europe/Berlin", "grade_scale": "de_1_5", "total_credits": "lots"})
    assert b"Numbers only" in bad.data
    assert me.post("/settings", data={"timezone": "Europe/Berlin"}).status_code == 400     # no CSRF


def test_empty_account_shows_guidance(me):
    for path, text in (("/study", "Nothing in progress"), ("/study?view=tree", "No curriculum yet"), ("/research", "No projects yet"), ("/", "No deadlines in the next weeks")):
        assert text in me.get(path).get_data(as_text=True), path


def test_study_time_uses_user_timezone(me):
    from datetime import datetime, timezone
    from app.models import Interval, Session
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        u.timezone = "Asia/Tokyo"
        s = Session(user_id=u.id, title="x", planned_on=date.today()); db.add(s); db.flush()
        now = datetime.now(timezone.utc)
        db.add(Interval(user_id=u.id, session_id=s.id, kind="focus", started_at=now - timedelta(minutes=30), ended_at=now))
        db.add(Interval(user_id=u.id, session_id=s.id, kind="break", started_at=now - timedelta(minutes=5), ended_at=now))
        db.commit()
        t = O.study_time(db, u, 14)
    assert t["total"] == 30 and len(t["days"]) == 14


def test_settings_title_is_clean(make_user):
    html = make_user().get("/settings").get_data(as_text=True)
    assert "<title>Settings · Pomodoro</title>" in html and html.count('id="claude"') == 1


def test_new_user_sees_getting_started_and_guide(make_user):
    c = make_user()
    today = c.get("/").get_data(as_text=True)
    assert "Getting started" in today and "0 of 5 done" in today and "/mcp" in today
    guide = c.get("/guide").get_data(as_text=True)
    assert "Connect Claude" in guide and "Add custom connector" in guide and 'data-copy="#mcp"' in guide


def test_export_and_delete_account(make_user):
    import json
    import re
    from app.db import SessionLocal
    from app.models import Course, User
    from app.services import records as R
    a, b = make_user("a@uni.de"), make_user("b@uni.de")
    with SessionLocal() as s:
        R.save(s, s.get(User, a.uid), "course", [R.CourseIn(name="A course")])
        R.save(s, s.get(User, b.uid), "course", [R.CourseIn(name="B course")])
    r = a.get("/settings/export")
    data = json.loads(r.get_data(as_text=True))
    assert "attachment" in r.headers["Content-Disposition"] and data["account"]["email"] == "a@uni.de"
    assert [c["name"] for c in data["courses"]] == ["A course"] and "oauth_grants" not in data
    token = re.search(r'name="csrf_token" value="([^"]+)"', a.get("/settings/delete").get_data(as_text=True)).group(1)
    assert a.post("/settings/delete", data={"csrf_token": token, "email": "b@uni.de"}).status_code == 400
    r = a.post("/settings/delete", data={"csrf_token": token, "email": "A@uni.de "})
    assert r.status_code == 302 and "deleted" in r.headers["Location"]
    with SessionLocal() as s:
        assert s.get(User, a.uid) is None and s.get(User, b.uid) is not None
        assert [c.name for c in s.query(Course).all()] == ["B course"]
    assert b"Up next" not in a.get("/").data                                   # signed out → landing


def test_invite_link_fills_in_the_code(client, google):
    from tests.conftest import sign_in
    page = client.get("/login?code=ABCD-EFGH<script>").get_data(as_text=True)
    assert "You've been invited" in page
    sign_in(client, google, sub="sub-new", email="new@uni.de")
    join = client.get("/join").get_data(as_text=True)
    assert 'value="ABCD-EFGHscript"' in join and "<script>" not in join          # only letters, digits and dashes kept


def test_search_finds_things_and_links_to_them(me):
    ids = seed(me.uid)
    html = me.get("/search?q=runge").get_data(as_text=True)
    assert "Runge–Kutta" in html and f"/study/courses/{ids['course']}#t-" in html
    html = me.get("/search?q=lit").get_data(as_text=True)
    assert "Lit review" in html and f"/research/projects/{ids['project']}#m-" in html
    assert "Nothing is called" in me.get("/search?q=zzzz").get_data(as_text=True)
    assert "2–200 characters" in me.get("/search?q=x").get_data(as_text=True)
    assert me.get("/search").status_code == 200


def test_durations_read_naturally():
    from app.views import duration
    assert str(duration(20)) == "<b>20</b> minutes" and str(duration(1)) == "<b>1</b> minute"
    assert str(duration(60)) == "<b>1</b> hour" and str(duration(160)) == "<b>2.7</b> hours"


def test_getting_started_matches_what_it_checks(make_user):
    today = make_user().get("/").get_data(as_text=True)
    assert "Add your courses" in today and "Or add a course yourself" in today      # a course added by hand counts
    assert "Pomodoro plugin" in today and "/guide#connect" in today                 # same advice as the Guide


def test_storage_shows_small_amounts_in_kb(make_user):
    c = make_user()
    assert "0 KB of 20 MB of notes used" in c.get("/settings").get_data(as_text=True)


def test_invite_page_has_no_sign_in_link(client):
    with client.session_transaction() as s:
        import time
        s["pending"] = {"sub": "x", "email": "new@uni.de", "name": "New", "at": int(time.time())}
    html = client.get("/join").get_data(as_text=True)
    assert "Enter your invite code" in html and ">Sign in</a>" not in html
