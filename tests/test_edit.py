"""Editing on the website: the generic record forms, one-click changes, ownership, and the live-update counter."""
import re
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.edit_web import FORMS
from app.models import Course, Deadline, LogEntry, Milestone, Paper, Project, ProjectPaper, Term, Topic, User
from app.services import records as R
from tests.conftest import csrf_from
from tests.test_pages import seed


@pytest.fixture
def me(make_user):
    return make_user("me@uni.de")


@pytest.fixture
def other(make_user):
    return make_user("other@uni.de")


def post_form(c, path, data, fetch=False):
    page = c.get(path.split("?")[0] if not path.endswith("/set") else "/settings").get_data(as_text=True)
    token = csrf_from(page) if 'name="csrf_token"' in page else c.csrf
    headers = {"X-Requested-With": "fetch", "X-CSRFToken": c.csrf} if fetch else {}
    return c.post(path, data={"csrf_token": token, **data}, headers=headers)


def version(uid) -> int:
    with SessionLocal() as db:
        return db.scalar(select(User.data_version).where(User.id == uid))


def row(model, **where):
    with SessionLocal() as db:
        return db.scalars(select(model).filter_by(**where)).first()


# ---------- forms ----------

@pytest.mark.parametrize("kind", sorted(FORMS))
def test_every_new_form_renders(me, kind):
    seed(me.uid)
    r = me.get(f"/edit/{kind}/new")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'name="csrf_token"' in html and "data-live" not in html.split("<main")[1].split(">")[0]   # edit pages don't live-refresh


def test_create_and_change_a_course(me):
    seed(me.uid)
    with SessionLocal() as db:
        term = Term(user_id=me.uid, name="WiSe 26/27"); db.add(term); db.commit(); term_id = str(term.id)
    r = post_form(me, "/edit/course/new", {"name": "Quantum Error Correction", "status": "active", "credits": "6,5",
                                           "term_id": term_id, "counts_for_gpa": "1", "color": "#2f7473"})
    assert r.status_code == 302
    c = row(Course, name="Quantum Error Correction")
    assert c.credits == Decimal("6.5") and str(c.term_id) == term_id and c.color == "#2f7473" and c.counts_for_gpa
    assert r.headers["Location"] == f"/study/courses/{c.id}"

    page = me.get(f"/edit/course/{c.id}").get_data(as_text=True)
    assert 'value="Quantum Error Correction"' in page and 'value="#2f7473" checked' in page
    # Change: everything on the form is sent, so emptied fields are cleared and an unticked box is False.
    r = post_form(me, f"/edit/course/{c.id}", {"name": "QEC", "status": "passed", "credits": "6", "grade": "1.7", "color": "",
                                              "term_id": "", "notes": "Oral exam, 30 min"})
    assert r.status_code == 302, re.findall(r'role="alert">([^<]*)', r.get_data(as_text=True))
    c = row(Course, id=c.id)
    assert (c.name, c.status, c.grade, c.color, c.term_id, c.counts_for_gpa, c.notes) == \
        ("QEC", "passed", Decimal("1.7"), "", None, False, "Oral exam, 30 min")


def test_form_errors_are_shown_and_input_kept(me):
    seed(me.uid)
    r = post_form(me, "/edit/course/new", {"name": "", "status": "active"})
    assert r.status_code == 400 and "Name: can&#39;t be empty." in r.get_data(as_text=True)
    r = post_form(me, "/edit/course/new", {"name": "X", "status": "nonsense"})
    assert r.status_code == 400 and "pick one of the options" in r.get_data(as_text=True)
    r = post_form(me, "/edit/course/new", {"name": "Keep me", "status": "active", "credits": "-3"})
    html = r.get_data(as_text=True)
    assert r.status_code == 400 and 'value="Keep me"' in html and "Credits" in html
    r = post_form(me, "/edit/course/new", {"name": "X", "status": "active", "color": "red; background:url(x)"})
    assert r.status_code == 400 and row(Course, name="X") is None


def test_other_users_rows_are_out_of_reach(me, other):
    ids = seed(other.uid)
    assert me.get(f"/edit/course/{ids['course']}").status_code == 404
    assert post_form(me, f"/edit/course/{ids['course']}", {"name": "mine now", "status": "active"}).status_code == 404
    assert post_form(me, f"/edit/course/{ids['course']}/delete", {}).status_code == 404
    # Pointing a new topic at someone else's course is refused, and nothing is created.
    r = post_form(me, "/edit/topic/new", {"course_id": ids["course"], "name": "Sneaky", "mastery": "0"})
    assert r.status_code == 400 and "doesn&#39;t exist" in r.get_data(as_text=True)
    assert row(Topic, name="Sneaky") is None
    assert me.post(f"/edit/milestone/{ids['project']}/set", data={"status": "done"}).status_code in (400, 404)
    assert me.get("/edit/nope/new").status_code == 404


def test_forms_need_the_csrf_token(me):
    seed(me.uid)
    r = me.post("/edit/course/new", data={"name": "No token", "status": "active"})
    assert r.status_code == 400 and row(Course, name="No token") is None


def test_project_links_and_parents(me):
    ids = seed(me.uid)
    r = post_form(me, "/edit/project/new", {"title": "Thesis", "kind": "thesis", "status": "idea",
                                            "links": "Overleaf | https://overleaf.com/x\nhttps://github.com/me/thesis"})
    assert r.status_code == 302
    p = row(Project, title="Thesis")
    assert p.links == [{"label": "Overleaf", "url": "https://overleaf.com/x"}, {"label": "", "url": "https://github.com/me/thesis"}]
    r = post_form(me, "/edit/project/new", {"title": "Bad", "kind": "other", "status": "idea", "links": "x | javascript:alert(1)"})
    assert r.status_code == 400 and row(Project, title="Bad") is None
    # deadlines and log entries belong to a course or a project through one "For" field
    r = post_form(me, "/edit/deadline/new?next=/", {"title": "Hand in", "type": "submission", "due_on": "2027-01-15",
                                                     "parent": f"c:{ids['course']}", "status": "todo"})
    assert r.status_code == 302 and r.headers["Location"] == "/"
    d = row(Deadline, title="Hand in")
    assert str(d.course_id) == ids["course"] and d.project_id is None and not d.confirmed
    r = post_form(me, "/edit/log_entry/new", {"title": "Read paper", "type": "reading", "parent": f"p:{ids['project']}",
                                              "minutes": "45", "reviewed": "1"})
    e = row(LogEntry, title="Read paper")
    assert r.status_code == 302 and str(e.project_id) == ids["project"] and e.minutes == 45 and e.reviewed
    assert e.occurred_on is not None


def test_new_paper_can_be_linked_to_a_project(me):
    ids = seed(me.uid)
    page = me.get(f"/edit/paper/new?link_project_id={ids['project']}").get_data(as_text=True)
    assert "Why it matters for Planted k-SAT" in page
    r = post_form(me, f"/edit/paper/new?link_project_id={ids['project']}",
                  {"title": "Survey propagation", "status": "to_read", "link_project_id": ids["project"], "why_relevant": "solver idea",
                   "tags": "sat, physics", "rating": ""})
    assert r.status_code == 302
    paper = row(Paper, title="Survey propagation")
    assert paper.tags == ["sat", "physics"]
    link = row(ProjectPaper, paper_id=paper.id)
    assert str(link.project_id) == ids["project"] and link.why_relevant == "solver idea"
    # and unlinked again with one click
    r = post_form(me, f"/edit/paper/{paper.id}/unlink", {"project_id": ids["project"], "next": "/research"})
    assert r.status_code == 302 and row(ProjectPaper, paper_id=paper.id) is None


def test_delete_asks_first_and_goes_somewhere_that_exists(me):
    ids = seed(me.uid)
    page = me.get(f"/edit/course/{ids['course']}/delete").get_data(as_text=True)
    assert "Its topics and notes are deleted too" in page
    assert row(Course, name="Numerical ODEs") is not None
    r = post_form(me, f"/edit/course/{ids['course']}/delete", {"next": f"/study/courses/{ids['course']}"})
    assert r.status_code == 302 and r.headers["Location"] == "/study"
    assert row(Course, name="Numerical ODEs") is None and row(Topic, name="Stiffness") is None


def test_next_must_be_one_of_our_pages(me):
    ids = seed(me.uid)
    r = post_form(me, "/edit/deadline/new?next=//evil.example", {"title": "T", "type": "other", "due_on": "2027-01-01", "status": "todo"})
    assert r.status_code == 302 and not r.headers["Location"].startswith("//") and "evil" not in r.headers["Location"]


# ---------- one-click changes ----------

def test_milestone_status_with_one_click(me):
    ids = seed(me.uid)
    m = row(Milestone, title="Experiments")
    r = post_form(me, f"/edit/milestone/{m.id}/set", {"status": "done"}, fetch=True)
    assert r.status_code == 200 and r.get_json()["ok"] and isinstance(r.get_json()["version"], int)
    m = row(Milestone, id=m.id)
    assert m.status == "done" and m.done_on is not None            # the date fills itself in
    post_form(me, f"/edit/milestone/{m.id}/set", {"status": "in_progress"}, fetch=True)
    m = row(Milestone, id=m.id)
    assert m.status == "in_progress" and m.done_on is None
    # without scripts it's a normal form post that goes back to the page
    r = post_form(me, f"/edit/milestone/{m.id}/set", {"status": "done", "next": f"/research/projects/{ids['project']}"})
    assert r.status_code == 302 and r.headers["Location"] == f"/research/projects/{ids['project']}"


def test_one_click_refuses_other_fields_and_values(me):
    seed(me.uid)
    m = row(Milestone, title="Experiments")
    for data in ({"status": "finished"}, {"title": "renamed"}, {}):
        r = post_form(me, f"/edit/milestone/{m.id}/set", data, fetch=True)
        assert r.status_code == 400 and r.get_json()["ok"] is False
    assert row(Milestone, id=m.id).title == "Experiments"
    for kind in ("session", "goal", "target", "note", "nope"):            # no one-click changes for these
        assert post_form(me, f"/edit/{kind}/{m.id}/set", {"status": "done"}, fetch=True).status_code == 404


def test_move_milestones(me):
    seed(me.uid)
    first, second = row(Milestone, title="Lit review"), row(Milestone, title="Experiments")
    post_form(me, f"/edit/milestone/{second.id}/set", {"move": "up"}, fetch=True)
    assert row(Milestone, id=second.id).position < row(Milestone, id=first.id).position
    post_form(me, f"/edit/milestone/{second.id}/set", {"move": "up"}, fetch=True)       # already first: no change
    assert row(Milestone, id=second.id).position < row(Milestone, id=first.id).position


def test_record_practice_on_a_topic(me):
    seed(me.uid)
    t = row(Topic, name="Stiffness")
    r = post_form(me, f"/edit/topic/{t.id}/practice", {"mastery": "2", "weak_point": "stiff vs. non-stiff"}, fetch=True)
    assert r.status_code == 200 and r.get_json()["message"] == "Recorded"
    t = row(Topic, id=t.id)
    assert t.mastery == 2 and t.next_review > date.today() and "stiff vs. non-stiff" in t.weak_points
    assert post_form(me, f"/edit/topic/{t.id}/practice", {"mastery": "7"}, fetch=True).status_code == 400


def test_deadline_done_and_back(me):
    seed(me.uid)
    d = row(Deadline, title="Exam")
    post_form(me, f"/edit/deadline/{d.id}/set", {"status": "done"}, fetch=True)
    assert row(Deadline, id=d.id).status == "done"
    assert "Exam" not in me.get("/").get_data(as_text=True).split("<h2>Deadlines")[1]      # done deadlines leave Today
    post_form(me, f"/edit/deadline/{d.id}/set", {"status": "todo"}, fetch=True)
    assert row(Deadline, id=d.id).status == "todo"


def test_pages_offer_the_edit_links(me):
    ids = seed(me.uid)
    proj = me.get(f"/research/projects/{ids['project']}").get_data(as_text=True)
    assert "/edit/project/" in proj and f"/edit/milestone/new?" in proj and "/set" in proj
    course = me.get(f"/study/courses/{ids['course']}").get_data(as_text=True)
    assert "/edit/course/" in course and "/practice" in course and "/edit/topic/new?" in course
    assert "/edit/paper/" in me.get("/research/papers").get_data(as_text=True)
    assert "/edit/log_entry/new" in me.get("/log").get_data(as_text=True)


# ---------- live updates ----------

def test_change_counter_moves_on_changes_only(me):
    seed(me.uid)
    v0 = version(me.uid)
    me.get("/"); me.get("/study"); me.get(f"/api/changes")
    assert version(me.uid) == v0                                    # reading changes nothing
    with SessionLocal() as db:
        u = db.get(User, me.uid)
        R.save(db, u, "deadline", [R.DeadlineIn(title="Claude added this", due_on=date.today() + timedelta(days=3))])
    v1 = version(me.uid)
    assert v1 == v0 + 1                                             # one bump per commit, not per row
    assert me.get("/api/changes").get_json() == {"v": v1}
    # the counter is per user
    with SessionLocal() as db:
        db.add(User(google_sub="x-2", email="x@uni.de")); db.commit()
    assert version(me.uid) == v1


def test_change_counter_needs_login(client):
    assert client.get("/api/changes").status_code == 401


def test_page_carries_the_counter(me):
    seed(me.uid)
    html = me.get("/study").get_data(as_text=True)
    m = re.search(r'name="data-version" content="(\d+)"', html)
    assert m and int(m.group(1)) == version(me.uid)
    assert 'id="main" data-live' in html


# ---------- study views ----------

def test_study_view_is_remembered(me):
    seed(me.uid)
    assert 'aria-current="page">Ongoing' in me.get("/study").get_data(as_text=True)
    me.get("/study?view=tree")
    html = me.get("/study").get_data(as_text=True)
    assert 'aria-current="page">Tree' in html and 'class="tree"' in html
    v = version(me.uid)
    me.get("/study?view=terms")
    assert version(me.uid) == v                                     # a view choice is not a data change
    assert "No term" in me.get("/study").get_data(as_text=True)
    assert me.get("/study?view=bogus").status_code == 200


# ---------- quick sessions ----------

def test_quick_session_can_be_named_and_linked_later(me):
    """A session started without a plan ("Quick focus") gets a real name and course afterwards; its log entry follows."""
    from tests.conftest import call
    ids = seed(me.uid)
    s = call(me, "POST", "/api/sessions", {"title": "Quick focus", "focus_min": 25, "rounds": 4}).get_json()
    call(me, "POST", f"/api/sessions/{s['id']}/finish")
    r = call(me, "PATCH", f"/api/sessions/{s['id']}", {"title": "Sheet 4, ex. 1", "course_id": ids["course"]})
    assert r.status_code == 200 and r.get_json()["context"] == "Numerical ODEs" and r.get_json()["color"].startswith("#")
    e = row(LogEntry, session_id=__import__("uuid").UUID(s["id"]))
    assert e.title == "Sheet 4, ex. 1" and str(e.course_id) == ids["course"]
    # both at once is refused; another user's course is not found
    assert call(me, "PATCH", f"/api/sessions/{s['id']}", {"course_id": ids["course"], "project_id": ids["project"]}).status_code == 400
    with SessionLocal() as db:
        u = User(google_sub="z", email="z@uni.de"); db.add(u); db.flush()
        theirs = Course(user_id=u.id, name="Theirs"); db.add(theirs); db.commit(); theirs_id = str(theirs.id)
    assert call(me, "PATCH", f"/api/sessions/{s['id']}", {"course_id": theirs_id}).status_code == 404


def test_one_click_changes_can_be_undone(me):
    seed(me.uid)
    m = row(Milestone, title="Experiments")
    r = post_form(me, f"/edit/milestone/{m.id}/set", {"status": "done"}, fetch=True).get_json()
    assert r["message"] == "Milestone marked done" and r["undo"] == {"status": "in_progress"}
    post_form(me, f"/edit/milestone/{m.id}/set", r["undo"], fetch=True)                 # what the Undo button sends
    m = row(Milestone, id=m.id)
    assert m.status == "in_progress" and m.done_on is None
    r = post_form(me, f"/edit/milestone/{m.id}/set", {"move": "up"}, fetch=True).get_json()
    assert r["undo"] == {"move": "down"}
    p = row(Paper, title="Random k-SAT")
    r = post_form(me, f"/edit/paper/{p.id}/set", {"rating": "4"}, fetch=True).get_json()
    assert r["undo"] == {"rating": ""} and row(Paper, id=p.id).rating == 4
    post_form(me, f"/edit/paper/{p.id}/set", r["undo"], fetch=True)
    assert row(Paper, id=p.id).rating is None


def test_new_milestones_go_last(me):
    ids = seed(me.uid)
    post_form(me, f"/edit/milestone/new?project_id={ids['project']}", {"project_id": ids["project"], "title": "Write up", "status": "planned"})
    order = [m.title for m in sorted(
        SessionLocal().scalars(select(Milestone).where(Milestone.project_id == __import__("uuid").UUID(ids["project"]))),
        key=lambda m: m.position)]
    assert order[-1] == "Write up"


def test_add_and_add_another_keeps_the_course(me):
    seed(me.uid)
    with SessionLocal() as db:
        cid = str(db.scalars(select(Course).where(Course.user_id == me.uid)).first().id)
    path = f"/edit/topic/new?course_id={cid}&next=/study/courses/{cid}"
    page = me.get(path).get_data(as_text=True)
    assert "Add and add another" in page
    r = me.post("/edit/topic/new", data={"csrf_token": csrf_from(page), "course_id": cid, "name": "Gaussian elimination",
                                         "mastery": "0", "next": f"/study/courses/{cid}", "again": "1"})
    assert r.status_code == 302 and "/edit/topic/new" in r.headers["Location"] and f"course_id={cid}" in r.headers["Location"]
    again = me.get(r.headers["Location"]).get_data(as_text=True)
    assert "Added “Gaussian elimination”" in again and f'value="{cid}" selected' in again
    assert row(Topic, name="Gaussian elimination") is not None
