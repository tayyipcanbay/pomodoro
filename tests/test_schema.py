"""The database itself enforces ownership and history rules."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal
from app.models import (Application, ApplicationContact, ApplicationEvent, CareerEntry, CareerSection,
                        CareerTrack, Course, Deadline, Goal, Interval, LogEntry, LogTopic, Milestone, Note,
                        Paper, Project, ProjectPaper, Requirement, Session, Topic, User)


@pytest.fixture
def two_users(app):
    with SessionLocal() as s:
        a, b = User(google_sub="a", email="a@x.de"), User(google_sub="b", email="b@x.de")
        s.add_all([a, b]); s.commit()
        return a.id, b.id


def add(*rows):
    with SessionLocal() as s:
        s.add_all(rows); s.commit()
        return [r.id for r in rows if hasattr(r, "id")]


def refused(*rows):
    with SessionLocal() as s, pytest.raises(IntegrityError):
        s.add_all(rows); s.commit()


def test_cannot_link_to_another_users_course(two_users):
    a, b = two_users
    [course_b] = add(Course(user_id=b, name="B's course"))
    refused(Topic(user_id=a, course_id=course_b, name="sneaky"))
    refused(Session(user_id=a, course_id=course_b, title="x", planned_on=date.today()))
    refused(LogEntry(user_id=a, course_id=course_b, title="x", occurred_on=date.today()))
    refused(Deadline(user_id=a, course_id=course_b, title="x", due_on=date.today()))
    refused(Note(user_id=a, course_id=course_b, title="x"))


def test_cannot_link_across_users_in_research(two_users):
    a, b = two_users
    [proj_b] = add(Project(user_id=b, title="B"))
    [paper_a] = add(Paper(user_id=a, title="A paper"))
    refused(Milestone(user_id=a, project_id=proj_b, title="x"))
    refused(ProjectPaper(user_id=a, project_id=proj_b, paper_id=paper_a))


def test_goals_and_topic_links_stay_inside_user(two_users):
    a, b = two_users
    [sess_b] = add(Session(user_id=b, title="b", planned_on=date.today()))
    refused(Goal(user_id=a, session_id=sess_b, text="x"))
    now = datetime.now(timezone.utc)
    refused(Interval(user_id=a, session_id=sess_b, kind="focus", started_at=now, ended_at=now))
    [course_a] = add(Course(user_id=a, name="A"))
    [topic_a] = add(Topic(user_id=a, course_id=course_a, name="t"))
    [log_b] = add(LogEntry(user_id=b, title="b", occurred_on=date.today()))
    refused(LogTopic(user_id=a, log_id=log_b, topic_id=topic_a))
    refused(LogTopic(user_id=b, log_id=log_b, topic_id=topic_a))


def test_career_entries_stay_inside_their_owner(two_users):
    a, b = two_users
    [section_b] = add(CareerSection(user_id=b, name="Experience", entry_type="experience"))
    refused(CareerEntry(user_id=a, section_id=section_b, title="sneaky"))
    [section_a] = add(CareerSection(user_id=a, name="Experience", entry_type="experience"))
    refused(CareerEntry(user_id=b, section_id=section_a, title="sneaky the other way"))


def test_applications_stay_inside_their_owner(two_users):
    a, b = two_users
    [track_b] = add(CareerTrack(user_id=b, name="B's track"))
    refused(Application(user_id=a, track_id=track_b, organisation="X", position="Y"))
    [app_b] = add(Application(user_id=b, organisation="X", position="Y"))
    refused(ApplicationEvent(user_id=a, application_id=app_b, occurred_on=date.today(), to_status="saved"))
    refused(ApplicationContact(user_id=a, application_id=app_b, name="sneaky"))


def test_deleting_an_application_takes_its_events_and_contacts(two_users):
    a, _ = two_users
    [app_a] = add(Application(user_id=a, organisation="X", position="Y"))
    add(ApplicationEvent(user_id=a, application_id=app_a, occurred_on=date.today(), to_status="saved"))
    add(ApplicationContact(user_id=a, application_id=app_a, name="A recruiter"))
    with SessionLocal() as db:
        db.delete(db.get(Application, app_a)); db.commit()
        assert db.scalars(select(ApplicationEvent)).all() == []
        assert db.scalars(select(ApplicationContact)).all() == []


def test_a_cleared_track_does_not_delete_the_application(two_users):
    a, _ = two_users
    [track_a] = add(CareerTrack(user_id=a, name="A track"))
    [app_a] = add(Application(user_id=a, track_id=track_a, organisation="X", position="Y"))
    with SessionLocal() as db:
        db.delete(db.get(CareerTrack, track_a)); db.commit()
        kept = db.get(Application, app_a)
        assert kept is not None and kept.track_id is None


def test_deleting_a_career_section_takes_its_entries(two_users):
    a, _ = two_users
    [s] = add(CareerSection(user_id=a, name="Projects", entry_type="normal"))
    add(CareerEntry(user_id=a, section_id=s, title="Flight logger"))
    with SessionLocal() as db:
        db.delete(db.get(CareerSection, s)); db.commit()
        assert db.scalars(select(CareerEntry)).all() == []


def test_course_or_project_not_both(two_users):
    a, _ = two_users
    [c] = add(Course(user_id=a, name="c"))
    [p] = add(Project(user_id=a, title="p"))
    refused(Session(user_id=a, course_id=c, project_id=p, title="x", planned_on=date.today()))
    refused(LogEntry(user_id=a, course_id=c, project_id=p, title="x", occurred_on=date.today()))


@pytest.mark.parametrize("row", [
    lambda u: Course(user_id=u, name="c", status="finished"),
    lambda u: CareerSection(user_id=u, name="s", entry_type="curriculum_vitae"),
    lambda u: CareerEntry(user_id=u, section_id=None, title="t"),
    lambda u: Topic(user_id=u, course_id=None, name="t"),
    lambda u: Session(user_id=u, title="x", planned_on=date.today(), focus_min=0),
    lambda u: Session(user_id=u, title="x", planned_on=date.today(), rounds=2, rounds_done=3),
    lambda u: LogEntry(user_id=u, title="x", occurred_on=date.today(), score_pct=120),
    lambda u: LogEntry(user_id=u, title="x", occurred_on=date.today(), type="party"),
    lambda u: Paper(user_id=u, title="p", rating=6),
    lambda u: Requirement(user_id=u, name="r", required_credits=-1),
])
def test_check_constraints(two_users, row):
    refused(row(two_users[0]))


def test_mastery_range(two_users):
    a, _ = two_users
    [c] = add(Course(user_id=a, name="c"))
    refused(Topic(user_id=a, course_id=c, name="t", mastery=4))


def test_interval_end_after_start(two_users):
    a, _ = two_users
    [s] = add(Session(user_id=a, title="x", planned_on=date.today()))
    now = datetime.now(timezone.utc)
    refused(Interval(user_id=a, session_id=s, kind="focus", started_at=now, ended_at=now - timedelta(seconds=1)))


def test_deleting_course_keeps_history(two_users):
    a, _ = two_users
    [c] = add(Course(user_id=a, name="c"))
    add(Topic(user_id=a, course_id=c, name="t"), Note(user_id=a, course_id=c, title="n"))
    [s, l, d] = add(Session(user_id=a, course_id=c, title="s", planned_on=date.today()),
                    LogEntry(user_id=a, course_id=c, title="l", occurred_on=date.today()),
                    Deadline(user_id=a, course_id=c, title="d", due_on=date.today()))
    with SessionLocal() as db:
        db.delete(db.get(Course, c)); db.commit()
        assert db.scalars(select(Topic)).all() == [] and db.scalars(select(Note)).all() == []
        for model, rid in ((Session, s), (LogEntry, l), (Deadline, d)):
            row = db.get(model, rid)
            assert row is not None and row.course_id is None and row.user_id == a   # user_id untouched


def test_deleting_user_removes_everything(two_users):
    a, b = two_users
    [c] = add(Course(user_id=a, name="c"))
    add(Topic(user_id=a, course_id=c, name="t"), Session(user_id=a, title="s", planned_on=date.today()))
    add(Course(user_id=b, name="keep"))
    with SessionLocal() as db:
        db.delete(db.get(User, a)); db.commit()
        assert [x.name for x in db.scalars(select(Course))] == ["keep"]
        assert db.scalars(select(Topic)).all() == [] and db.scalars(select(Session)).all() == []


def test_one_log_entry_per_session(two_users):
    a, _ = two_users
    [s] = add(Session(user_id=a, title="s", planned_on=date.today()))
    add(LogEntry(user_id=a, session_id=s, title="l", occurred_on=date.today()))
    refused(LogEntry(user_id=a, session_id=s, title="l2", occurred_on=date.today()))
