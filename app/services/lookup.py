"""Reads shaped for Claude: one overview to start from, plus filtered lists and search."""

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DB

from app.models import (Course, Deadline, LogEntry, LogTopic, Milestone, Note, NoteTopic, Paper, Project, Session, Term,
                        Topic, User)
from app import plans
from app.services.chains import chains
from app.services import overview as O
from app.services import sessions as S
from app.services.common import Invalid, owned, today
from app.services.records import dump

MAX_RANGE_DAYS = 120


def overview(db: DB, user: User) -> dict:
    p = O.profile(db, user)
    unreviewed = db.scalar(select(func.count()).select_from(LogEntry)
                           .where(LogEntry.user_id == user.id, LogEntry.reviewed.is_(False)))
    term = O.current_term(db, user)
    return {
        # The email tells apart two accounts with the same name (e.g. a test account), so Claude can check
        # which account the connector is signed in to before writing anything.
        "user": {"name": user.name, "email": user.email, "timezone": user.timezone, "today": today(user).isoformat()},
        "profile": {"institution": p.institution, "programme": p.programme, "grade_scale": p.grade_scale,
                    "total_credits": float(p.total_credits) if p.total_credits is not None else None,
                    "gpa_target": float(p.gpa_target) if p.gpa_target is not None else None,
                    "context": p.context},
        "current_term": dump(term) if term else None,
        "sessions_today": S.list_for_day(db, user)["sessions"],
        "due_reviews": O.due_reviews(db, user, limit=15),
        "deadlines_next_21_days": O.deadlines(db, user, days_ahead=21),
        "active_courses": O.active_courses(db, user),
        "active_projects": [x for x in O.projects(db, user) if x["status"] == "active"],
        "log_entries_to_review": unreviewed,
        "focus_minutes_last_7_days": O.study_time(db, user, days=7),
        "storage": plans.usage(db, user),
        "chains": [{k: c[k] for k in ("id", "title", "streak", "best", "unit", "progress", "met_now")} for c in chains(db, user)],
    }


def _range(start: date | None, end: date | None, user: User, default_days: int) -> tuple[date, date]:
    end = end or today(user)
    start = start or end - timedelta(days=default_days - 1)
    if start > end:
        raise Invalid("start is after end.")
    if (end - start).days > MAX_RANGE_DAYS:
        raise Invalid(f"Ask for at most {MAX_RANGE_DAYS} days at a time.")
    return start, end


def sessions_between(db: DB, user: User, start: date | None = None, end: date | None = None,
                     status: str | None = None) -> dict:
    start, end = _range(start, end, user, 1)
    q = select(Session).where(Session.user_id == user.id, Session.planned_on >= start, Session.planned_on <= end)
    if status:
        q = q.where(Session.status == status)
    rows = db.scalars(q.order_by(Session.planned_on, Session.position, Session.created_at).limit(200)).all()
    return {"from": start.isoformat(), "to": end.isoformat(), "sessions": S.serialize(db, user, rows)}


def log(db: DB, user: User, start: date | None = None, end: date | None = None, course_id=None, project_id=None,
        unreviewed_only: bool = False, limit: int = 50) -> dict:
    start, end = _range(start, end, user, 14)
    q = (select(LogEntry, Course.name, Project.title)
         .outerjoin(Course, (Course.id == LogEntry.course_id) & (Course.user_id == user.id))
         .outerjoin(Project, (Project.id == LogEntry.project_id) & (Project.user_id == user.id))
         .where(LogEntry.user_id == user.id, LogEntry.occurred_on >= start, LogEntry.occurred_on <= end))
    if course_id:
        q = q.where(LogEntry.course_id == owned(db, Course, user, course_id).id)
    if project_id:
        q = q.where(LogEntry.project_id == owned(db, Project, user, project_id).id)
    if unreviewed_only:
        q = q.where(LogEntry.reviewed.is_(False))
    rows = db.execute(q.order_by(LogEntry.occurred_on.desc(), LogEntry.created_at.desc()).limit(min(max(limit, 1), 200))).all()
    ids = [e.id for e, _, _ in rows]
    topics = {}
    if ids:
        for lid, tid, name in db.execute(select(LogTopic.log_id, Topic.id, Topic.name)
                                         .join(Topic, (Topic.id == LogTopic.topic_id) & (Topic.user_id == user.id))
                                         .where(LogTopic.user_id == user.id, LogTopic.log_id.in_(ids))):
            topics.setdefault(lid, []).append({"id": str(tid), "name": name})
    entries = [{**dump(e), "context": cname or ptitle or "", "topics": topics.get(e.id, [])} for e, cname, ptitle in rows]
    return {"from": start.isoformat(), "to": end.isoformat(), "minutes": sum(e["minutes"] or 0 for e in entries),
            "entries": entries}


def topics(db: DB, user: User, course_id=None, due_only: bool = False) -> list[dict]:
    q = (select(Topic, Course.name).join(Course, (Course.id == Topic.course_id) & (Course.user_id == user.id))
         .where(Topic.user_id == user.id))
    if course_id:
        q = q.where(Topic.course_id == owned(db, Course, user, course_id).id)
    if due_only:
        q = q.where(Topic.next_review <= today(user))
    rows = db.execute(q.order_by(Course.name, Topic.week.nulls_last(), Topic.position, Topic.name).limit(500)).all()
    return [{**dump(t), "course": cname} for t, cname in rows]


def terms(db: DB, user: User) -> list[dict]:
    return [dump(t) for t in db.scalars(select(Term).where(Term.user_id == user.id).order_by(Term.starts_on.nulls_last()))]


def note(db: DB, user: User, note_id) -> dict:
    n = owned(db, Note, user, note_id)
    tps = db.execute(select(Topic.id, Topic.name).join(NoteTopic, (NoteTopic.topic_id == Topic.id) & (NoteTopic.user_id == user.id))
                     .where(Topic.user_id == user.id, NoteTopic.note_id == n.id)).all()
    return {**O.note(db, user, n.id), "topics": [{"id": str(i), "name": nm} for i, nm in tps]}


def search(db: DB, user: User, query: str, limit: int = 8) -> dict:
    """Find records by name/title (case-insensitive substring). Use it to look up ids."""
    q = (query or "").strip()
    if len(q) < 2 or len(q) > 200:
        raise Invalid("Search for 2–200 characters.")
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

    def find(model, col, *extra):
        rows = db.execute(select(model.id, col, *extra).where(model.user_id == user.id, col.ilike(like, escape="\\"))
                          .order_by(col).limit(limit)).all()
        return [{"id": str(r[0]), "name": r[1], **({"in": r[2]} if len(r) > 2 and r[2] else {})} for r in rows]

    def find_topics():
        rows = db.execute(select(Topic.id, Topic.name, Course.name, Course.id)
                          .join(Course, (Course.id == Topic.course_id) & (Course.user_id == user.id))
                          .where(Topic.user_id == user.id, Topic.name.ilike(like, escape="\\")).order_by(Topic.name).limit(limit)).all()
        return [{"id": str(i), "name": n, "in": c, "course_id": str(ci)} for i, n, c, ci in rows]

    def find_milestones():
        rows = db.execute(select(Milestone.id, Milestone.title, Project.title, Project.id)
                          .join(Project, (Project.id == Milestone.project_id) & (Project.user_id == user.id))
                          .where(Milestone.user_id == user.id, Milestone.title.ilike(like, escape="\\"))
                          .order_by(Milestone.title).limit(limit)).all()
        return [{"id": str(i), "name": n, "in": p, "project_id": str(pi)} for i, n, p, pi in rows]

    found = {
        "courses": find(Course, Course.name),
        "topics": find_topics(),
        "projects": find(Project, Project.title),
        "milestones": find_milestones(),
        "papers": find(Paper, Paper.title),
        "notes": find(Note, Note.title),
        "deadlines": find(Deadline, Deadline.title),
        "sessions": find(Session, Session.title),
        "terms": find(Term, Term.name),
    }
    return {k: v for k, v in found.items() if v}

