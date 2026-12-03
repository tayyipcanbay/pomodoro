"""Write services used by the Claude connector."""

from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Course, NoteTopic, ProjectPaper, Topic, User
from app.services import lookup
from app.services import records as R
from app.services.common import Invalid, NotFound, today


@pytest.fixture
def db(app):
    with SessionLocal() as s:
        yield s


def mk(db, email):
    u = User(google_sub="s-" + email, email=email, name=email[:3])
    db.add(u); db.commit()
    return u


def save(db, u, kind, *items):
    return R.save(db, u, kind, [R.KINDS[kind].schema(**i) for i in items])


def test_create_update_and_partial_fields(db):
    u = mk(db, "a@x.de")
    [req] = save(db, u, "requirement", {"name": "Math", "required_credits": 18})
    [c] = save(db, u, "course", {"name": "Numerical ODEs", "credits": 6, "requirement_id": req["id"], "status": "active"})
    assert c["status"] == "active" and c["credits"] == 6.0 and c["attempt"] == 1
    [c2] = save(db, u, "course", {"id": c["id"], "grade": 1.7})
    assert c2["grade"] == 1.7 and c2["name"] == "Numerical ODEs" and c2["requirement_id"] == req["id"]
    [c3] = save(db, u, "course", {"id": c["id"], "notes": None, "requirement_id": None})
    assert c3["notes"] == "" and c3["requirement_id"] is None


def test_required_fields_and_choices(db):
    u = mk(db, "b@x.de")
    with pytest.raises(Invalid):
        save(db, u, "course", {"credits": 5})
    with pytest.raises(Invalid):
        save(db, u, "topic", {"name": "no course"})
    with pytest.raises(ValidationError):
        R.CourseIn(name="x", status="nonsense")
    with pytest.raises(ValidationError):
        R.CourseIn(name="x", unknown_field=1)
    [c] = save(db, u, "course", {"name": "C"})
    with pytest.raises(Invalid):
        save(db, u, "course", {"id": c["id"], "name": None})
    with pytest.raises(Invalid):
        save(db, u, "course", {"id": c["id"], "status": None})


def test_urls_and_colors_are_checked():
    with pytest.raises(ValidationError):
        R.CourseIn(name="x", materials_url="javascript:alert(1)")
    with pytest.raises(ValidationError):
        R.ProjectIn(title="x", links=[{"url": "data:text/html,hi"}])
    with pytest.raises(ValidationError):
        R.CourseIn(name="x", color="red;background:url(x)")
    assert R.CourseIn(name="x", materials_url="https://drive.google.com/x", color="#aabbcc")


def test_cannot_point_at_other_users_rows(db):
    a, b = mk(db, "c@x.de"), mk(db, "d@x.de")
    [bc] = save(db, b, "course", {"name": "B's course"})
    [bt] = save(db, b, "topic", {"course_id": bc["id"], "name": "B topic"})
    with pytest.raises(NotFound):
        save(db, a, "topic", {"course_id": bc["id"], "name": "sneaky"})
    with pytest.raises(NotFound):
        save(db, a, "course", {"id": bc["id"], "name": "renamed"})
    with pytest.raises(NotFound):
        save(db, a, "note", {"title": "n", "topic_ids": [bt["id"]]})
    with pytest.raises(NotFound):
        R.delete(db, a, "course", [bc["id"]])
    with pytest.raises(NotFound):
        R.review_topic(db, a, bt["id"], 3)
    db.expire_all()
    assert db.get(Course, bc["id"]).name == "B's course"


def test_course_or_project_not_both(db):
    u = mk(db, "e@x.de")
    [c] = save(db, u, "course", {"name": "C"})
    [p] = save(db, u, "project", {"title": "P"})
    with pytest.raises(Invalid):
        save(db, u, "deadline", {"title": "d", "due_on": "2027-01-01", "course_id": c["id"], "project_id": p["id"]})
    [d] = save(db, u, "deadline", {"title": "d", "due_on": "2027-01-01", "course_id": c["id"]})
    with pytest.raises(Invalid):
        save(db, u, "deadline", {"id": d["id"], "project_id": p["id"]})
    [d2] = save(db, u, "deadline", {"id": d["id"], "project_id": p["id"], "course_id": None})
    assert d2["project_id"] == p["id"] and d2["course_id"] is None


def test_all_or_nothing(db):
    u = mk(db, "f@x.de")
    with pytest.raises(Invalid):
        save(db, u, "course", {"name": "ok one"}, {"credits": 3})
    assert db.scalars(select(Course).where(Course.user_id == u.id)).all() == []
    save(db, u, "term", {"name": "WiSe"})
    with pytest.raises(Invalid):
        save(db, u, "term", {"name": "WiSe"})


def test_note_topics_and_paper_links(db):
    u = mk(db, "g@x.de")
    [c] = save(db, u, "course", {"name": "C"})
    t1, t2 = save(db, u, "topic", {"course_id": c["id"], "name": "T1"}, {"course_id": c["id"], "name": "T2"})
    [n] = save(db, u, "note", {"title": "L1", "course_id": c["id"], "body": "x" * 1000, "topic_ids": [t1["id"], t2["id"]]})
    assert n["body"] == "[1000 characters]"
    save(db, u, "note", {"id": n["id"], "topic_ids": [t2["id"]]})
    links = db.scalars(select(NoteTopic.topic_id).where(NoteTopic.note_id == n["id"])).all()
    assert [str(x) for x in links] == [t2["id"]]
    save(db, u, "note", {"id": n["id"], "title": "L1 renamed"})          # topics untouched when not given
    assert len(lookup.note(db, u, n["id"])["topics"]) == 1

    [p] = save(db, u, "project", {"title": "P", "links": [{"label": "repo", "url": "https://github.com/x"}]})
    assert p["links"] == [{"label": "repo", "url": "https://github.com/x"}]
    [pa] = save(db, u, "paper", {"title": "Paper", "tags": ["sat"], "link_project_id": p["id"], "why_relevant": "core"})
    assert db.get(ProjectPaper, (p["id"], pa["id"])).why_relevant == "core"
    save(db, u, "paper", {"id": pa["id"], "unlink_project_id": p["id"]})
    assert db.get(ProjectPaper, (p["id"], pa["id"])) is None


def test_review_spacing(db):
    u = mk(db, "h@x.de")
    [c] = save(db, u, "course", {"name": "C"})
    [t] = save(db, u, "topic", {"course_id": c["id"], "name": "T", "mastery": 1})
    d = today(u)
    assert t["next_review"] == (d + timedelta(days=2)).isoformat()
    t = R.review_topic(db, u, t["id"], 3)
    assert t["next_review"] == (d + timedelta(days=12)).isoformat() and t["last_reviewed"] == d.isoformat()
    t = R.review_topic(db, u, t["id"], 2, weak_point="mixes up A- and L-stability")
    assert t["next_review"] == (d + timedelta(days=1)).isoformat()
    assert "A- and L-stability" in t["weak_points"]
    t = R.review_topic(db, u, t["id"], 2, clear_weak_points=True)
    assert t["weak_points"] == ""
    with pytest.raises(Invalid):
        R.review_topic(db, u, t["id"], 4)


def test_delete_and_profile(db):
    u = mk(db, "i@x.de")
    [c] = save(db, u, "course", {"name": "C"})
    save(db, u, "topic", {"course_id": c["id"], "name": "T"})
    assert R.delete(db, u, "course", [c["id"]]) == 1
    assert db.scalars(select(Topic).where(Topic.user_id == u.id)).all() == []
    with pytest.raises(Invalid):
        R.delete(db, u, "user", [str(u.id)])
    p = R.save_profile(db, u, R.ProfileIn(institution="TUHH", timezone="America/New_York", context="Be brief."))
    assert p["institution"] == "TUHH" and p["timezone"] == "America/New_York"
    with pytest.raises(Invalid):
        R.save_profile(db, u, R.ProfileIn(timezone="Mars/Olympus"))


def test_search_escapes_wildcards(db):
    u, other = mk(db, "j@x.de"), mk(db, "k@x.de")
    save(db, u, "course", {"name": "Parallel Systems"}, {"name": "100% Math"})
    save(db, other, "course", {"name": "Parallel Other"})
    found = lookup.search(db, u, "parallel")
    assert [x["name"] for x in found["courses"]] == ["Parallel Systems"]
    assert [x["name"] for x in lookup.search(db, u, "0%")["courses"]] == ["100% Math"]
    assert lookup.search(db, u, "%%") == {}
