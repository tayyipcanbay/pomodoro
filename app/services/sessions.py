"""Focus sessions: plan, run with the timer, finish (which writes the log entry)."""

import uuid
from datetime import date, datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session as DB

from app import plans
from app.models import Course, Goal, Interval, LogEntry, LogTopic, Project, Session, SessionTopic, Topic, User
from app.services.common import Invalid, iso, now, owned, owned_id_or_none, today, tz

LEFTOVER_DAYS = 7
MAX_GOALS = 20


# ---------- input shapes ----------

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SessionIn(Strict):
    title: str = Field(min_length=1, max_length=300)
    planned_on: date | None = None                 # default: the user's today
    course_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    focus_min: int = Field(default=25, ge=1, le=180)
    break_min: int = Field(default=5, ge=1, le=60)
    long_break_min: int = Field(default=15, ge=1, le=60)
    long_break_every: int = Field(default=4, ge=1, le=12)
    rounds: int = Field(default=4, ge=1, le=20)
    open_ended: bool = False
    goals: list[str] = Field(default_factory=list, max_length=MAX_GOALS)
    topic_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    position: int | None = Field(default=None, ge=0, le=1000)

    @field_validator("goals")
    @classmethod
    def _goals(cls, v):
        v = [g.strip() for g in v if g and g.strip()]
        if any(len(g) > 500 for g in v):
            raise ValueError("a goal is longer than 500 characters")
        return v


class SessionPatch(Strict):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    planned_on: date | None = None
    status: str | None = Field(default=None, pattern="^(planned|active|done|skipped)$")
    notes: str | None = Field(default=None, max_length=20000)
    rounds_done: int | None = Field(default=None, ge=0, le=20)
    focus_min: int | None = Field(default=None, ge=1, le=180)
    break_min: int | None = Field(default=None, ge=1, le=60)
    rounds: int | None = Field(default=None, ge=1, le=20)
    open_ended: bool | None = None
    position: int | None = Field(default=None, ge=0, le=1000)
    course_id: uuid.UUID | None = None            # set one to link the session (the other is cleared)
    project_id: uuid.UUID | None = None


class Reorder(Strict):
    planned_on: date
    ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)


class GoalIn(Strict):
    text: str = Field(min_length=1, max_length=500)


class GoalPatch(Strict):
    text: str | None = Field(default=None, min_length=1, max_length=500)
    done: bool | None = None
    stuck: bool | None = None


class GoalEdit(Strict):
    id: uuid.UUID | None = None                   # None = a new goal
    text: str = Field(min_length=1, max_length=500)
    remove: bool = False


class SessionEdit(Strict):
    """The whole session form on the website: details and goals, saved together."""
    title: str = Field(min_length=1, max_length=300)
    planned_on: date
    course_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    focus_min: int = Field(default=25, ge=1, le=180)
    break_min: int = Field(default=5, ge=1, le=60)
    rounds: int = Field(default=4, ge=1, le=20)
    open_ended: bool = False
    status: str | None = Field(default=None, pattern="^(planned|skipped)$")
    goals: list[GoalEdit] = Field(default_factory=list, max_length=MAX_GOALS * 2)


class IntervalIn(Strict):
    kind: str = Field(pattern="^(focus|break|long_break)$")
    started_at: datetime
    ended_at: datetime
    completed: bool = False


# ---------- reading ----------

def _labels(db: DB, user: User, sessions: list[Session]) -> dict:
    cids = {s.course_id for s in sessions if s.course_id}
    pids = {s.project_id for s in sessions if s.project_id}
    from app.colors import course_color
    names = {}
    if cids:
        names.update({c.id: (c.name, course_color(c.id, c.color))
                      for c in db.scalars(select(Course).where(Course.user_id == user.id, Course.id.in_(cids)))})
    if pids:
        names.update({p.id: (p.title, course_color(p.id, ""))
                      for p in db.scalars(select(Project).where(Project.user_id == user.id, Project.id.in_(pids)))})
    return names


def _focus_minutes(db: DB, user: User, session_ids) -> dict:
    if not session_ids:
        return {}
    rows = db.execute(
        select(Interval.session_id, func.sum(func.extract("epoch", Interval.ended_at - Interval.started_at)))
        .where(Interval.user_id == user.id, Interval.session_id.in_(session_ids), Interval.kind == "focus")
        .group_by(Interval.session_id)
    ).all()
    return {sid: round(float(secs or 0) / 60) for sid, secs in rows}


def serialize(db: DB, user: User, sessions: list[Session]) -> list[dict]:
    ids = [s.id for s in sessions]
    goals = {}
    if ids:
        for g in db.scalars(select(Goal).where(Goal.user_id == user.id, Goal.session_id.in_(ids)).order_by(Goal.position, Goal.created_at)):
            goals.setdefault(g.session_id, []).append(
                {"id": str(g.id), "text": g.text, "done": g.done_at is not None, "stuck": g.stuck})
    topics = {}
    if ids:
        for sid, tid, name in db.execute(
                select(SessionTopic.session_id, Topic.id, Topic.name)
                .join(Topic, (Topic.id == SessionTopic.topic_id) & (Topic.user_id == user.id))
                .where(SessionTopic.user_id == user.id, SessionTopic.session_id.in_(ids))):
            topics.setdefault(sid, []).append({"id": str(tid), "name": name})
    names = _labels(db, user, sessions)
    minutes = _focus_minutes(db, user, ids)
    return [{
        "id": str(s.id), "title": s.title, "planned_on": iso(s.planned_on), "position": s.position,
        "course_id": str(s.course_id) if s.course_id else None,
        "project_id": str(s.project_id) if s.project_id else None,
        "context": names.get(s.course_id or s.project_id, ("", ""))[0],
        "color": names.get(s.course_id or s.project_id, ("", ""))[1],
        "focus_min": s.focus_min, "break_min": s.break_min, "long_break_min": s.long_break_min,
        "long_break_every": s.long_break_every, "rounds": s.rounds, "rounds_done": s.rounds_done,
        "open_ended": s.open_ended,
        "status": s.status, "notes": s.notes, "source": s.source,
        "started_at": iso(s.started_at), "finished_at": iso(s.finished_at),
        "focused_minutes": minutes.get(s.id, 0),
        "goals": goals.get(s.id, []), "topics": topics.get(s.id, []),
    } for s in sessions]


def list_for_day(db: DB, user: User, day: date | None = None) -> dict:
    """That day's sessions, plus planned/active ones left over from the past week."""
    day = day or today(user)
    since = day - timedelta(days=LEFTOVER_DAYS)
    rows = db.scalars(
        select(Session).where(
            Session.user_id == user.id,
            (Session.planned_on == day)
            | ((Session.planned_on >= since) & (Session.planned_on < day) & Session.status.in_(("planned", "active"))),
        ).order_by(Session.planned_on, Session.position, Session.created_at)
    ).all()
    return {"today": day.isoformat(), "sessions": serialize(db, user, rows)}


def get(db: DB, user: User, session_id) -> dict:
    return serialize(db, user, [owned(db, Session, user, session_id)])[0]


# ---------- writing ----------

def create(db: DB, user: User, data: SessionIn, source: str = "web") -> dict:
    plans.ensure_room(db, user)                   # storage limit (app/plans.py)
    if data.course_id and data.project_id:
        raise Invalid("A session belongs to a course or a project, not both.")
    day = data.planned_on or today(user)
    if data.position is None:
        last = db.scalar(select(func.max(Session.position)).where(Session.user_id == user.id, Session.planned_on == day))
        position = (last or 0) + 1
    else:
        position = data.position
    s = Session(
        user_id=user.id, title=data.title, planned_on=day, position=position,
        course_id=owned_id_or_none(db, Course, user, data.course_id),
        project_id=owned_id_or_none(db, Project, user, data.project_id),
        focus_min=data.focus_min, break_min=data.break_min, long_break_min=data.long_break_min,
        long_break_every=data.long_break_every, rounds=data.rounds, open_ended=data.open_ended, source=source,
    )
    db.add(s)
    db.flush()
    for i, text in enumerate(data.goals):
        db.add(Goal(user_id=user.id, session_id=s.id, position=i, text=text))
    for tid in dict.fromkeys(data.topic_ids):
        db.add(SessionTopic(user_id=user.id, session_id=s.id, topic_id=owned(db, Topic, user, tid).id))
    db.commit()
    return get(db, user, s.id)


def update(db: DB, user: User, session_id, patch: SessionPatch) -> dict:
    if patch.model_fields_set & {"notes", "title"}:                 # the timer's own updates always go through
        plans.ensure_room(db, user)
    s = owned(db, Session, user, session_id)
    fields = patch.model_dump(exclude_unset=True)
    for key in ("title", "planned_on", "notes", "focus_min", "break_min", "position", "open_ended"):
        if key in fields and fields[key] is not None:
            setattr(s, key, fields[key])
    if fields.get("rounds") is not None:
        s.rounds = fields["rounds"]
        s.rounds_done = min(s.rounds_done, s.rounds)
    if fields.get("rounds_done") is not None:
        s.rounds_done = min(fields["rounds_done"], s.rounds)
    if "course_id" in fields or "project_id" in fields:
        if fields.get("course_id") and fields.get("project_id"):
            raise Invalid("A session belongs to a course or a project, not both.")
        s.course_id = owned_id_or_none(db, Course, user, fields.get("course_id"))
        s.project_id = owned_id_or_none(db, Project, user, fields.get("project_id"))
    if {"title", "course_id", "project_id"} & fields.keys():    # keep a finished session's log entry in step
        entry = db.scalar(select(LogEntry).where(LogEntry.user_id == user.id, LogEntry.session_id == s.id))
        if entry is not None:
            entry.title = s.title
            entry.course_id, entry.project_id = s.course_id, s.project_id
    status = fields.get("status")
    if status and status != s.status:
        if status == "active" and s.started_at is None:
            s.started_at = now()
        if status == "done":
            db.flush()
            return finish(db, user, s.id)
        if s.status == "done" and status != "done":
            s.finished_at = None              # reopened; its log entry stays and is updated on the next finish
        s.status = status
    db.commit()
    return get(db, user, s.id)


def day_focus(db: DB, user: User, day: date) -> dict:
    """One day's real focus minutes grouped by course/project (for the focus-per-day chart drill-down)."""
    zone = tz(user)
    local_day = func.date(func.timezone(str(zone), Interval.started_at))
    rows = db.execute(
        select(Interval.session_id, func.sum(func.extract("epoch", Interval.ended_at - Interval.started_at)))
        .where(Interval.user_id == user.id, Interval.kind == "focus", local_day == day, Interval.session_id.isnot(None))
        .group_by(Interval.session_id)
    ).all()
    mins = {sid: m for sid, m in ((sid, round(float(s or 0) / 60)) for sid, s in rows) if m > 0}
    if not mins:
        return {"date": day.isoformat(), "total": 0, "groups": []}
    sessions = db.scalars(select(Session).where(Session.user_id == user.id, Session.id.in_(list(mins)))).all()
    labels = _labels(db, user, sessions)
    groups: dict = {}
    for s in sessions:
        key = s.course_id or s.project_id
        name, color = labels.get(key, ("Unassigned", "")) if key else ("Unassigned", "")
        g = groups.setdefault(key or "none", {"context": name, "color": color, "minutes": 0, "sessions": []})
        g["minutes"] += mins[s.id]
        g["sessions"].append({"title": s.title, "minutes": mins[s.id]})
    out = sorted(groups.values(), key=lambda x: -x["minutes"])
    for g in out:
        g["sessions"].sort(key=lambda x: -x["minutes"])
    return {"date": day.isoformat(), "total": sum(g["minutes"] for g in out), "groups": out}


def reorder(db: DB, user: User, day: date, ids: list) -> dict:
    """Drag-and-drop: put the given sessions on `day` in this order. Only planned/active ones move,
    so a finished session can't be silently re-dated. Ids that aren't the user's are ignored."""
    rows = {s.id: s for s in db.scalars(select(Session).where(Session.user_id == user.id, Session.id.in_(ids)))}
    for i, sid in enumerate(ids):
        s = rows.get(sid)
        if s is not None and s.status in ("planned", "active"):
            s.planned_on = day
            s.position = i
    db.commit()
    return {"ok": True}


def save_form(db: DB, user: User, session_id, data: SessionEdit) -> dict:
    """Create (session_id None) or update a session with its goals in one transaction."""
    plans.ensure_room(db, user)                   # storage limit (app/plans.py)
    if data.course_id and data.project_id:
        raise Invalid("A session belongs to a course or a project, not both.")
    try:
        if session_id is None:
            last = db.scalar(select(func.max(Session.position)).where(Session.user_id == user.id, Session.planned_on == data.planned_on))
            s = Session(user_id=user.id, position=(last or 0) + 1, source="web")
            db.add(s)
        else:
            s = owned(db, Session, user, session_id)
            if s.planned_on != data.planned_on:          # moved to another day: put it at the end there
                last = db.scalar(select(func.max(Session.position)).where(Session.user_id == user.id, Session.planned_on == data.planned_on))
                s.position = (last or 0) + 1
        s.title, s.planned_on = data.title, data.planned_on
        s.course_id = owned_id_or_none(db, Course, user, data.course_id)
        s.project_id = owned_id_or_none(db, Project, user, data.project_id)
        s.focus_min, s.break_min, s.rounds = data.focus_min, data.break_min, data.rounds
        s.open_ended = data.open_ended
        s.rounds_done = min(s.rounds_done or 0, s.rounds)
        if data.status and s.status in ("planned", "skipped"):
            s.status = data.status
        db.flush()

        position = 0
        for g in data.goals:
            if g.id is not None:
                goal = owned(db, Goal, user, g.id)
                if goal.session_id != s.id:
                    raise Invalid("That goal belongs to another session.")
                if g.remove:
                    db.delete(goal)
                    continue
                goal.text, goal.position = g.text, position
            elif not g.remove:
                db.add(Goal(user_id=user.id, session_id=s.id, position=position, text=g.text))
            position += 1
        db.flush()
        count = db.scalar(select(func.count()).select_from(Goal).where(Goal.user_id == user.id, Goal.session_id == s.id))
        if count > MAX_GOALS:
            raise Invalid(f"A session can have at most {MAX_GOALS} goals.")
        db.commit()
    except Exception:
        db.rollback()
        raise
    return get(db, user, s.id)


def finish(db: DB, user: User, session_id) -> dict:
    """Mark done and write (or refresh) the session's log entry with real focus minutes."""
    s = owned(db, Session, user, session_id)
    s.status = "done"
    s.finished_at = s.finished_at or now()
    db.flush()
    minutes = _focus_minutes(db, user, [s.id]).get(s.id, 0)
    goals = db.scalars(select(Goal).where(Goal.user_id == user.id, Goal.session_id == s.id).order_by(Goal.position)).all()
    lines = [("✓ " if g.done_at else "⚠ " if g.stuck else "○ ") + g.text for g in goals]
    entry = db.scalar(select(LogEntry).where(LogEntry.user_id == user.id, LogEntry.session_id == s.id))
    if entry is None:
        entry = LogEntry(user_id=user.id, session_id=s.id, type="focus", reviewed=False,
                         occurred_on=s.finished_at.astimezone(tz(user)).date())
        db.add(entry)
    entry.title = s.title
    entry.course_id, entry.project_id = s.course_id, s.project_id
    entry.minutes = minutes
    entry.takeaways = s.notes
    entry.body = "\n".join(lines)
    db.flush()
    topic_ids = db.scalars(select(SessionTopic.topic_id).where(SessionTopic.user_id == user.id, SessionTopic.session_id == s.id)).all()
    db.execute(delete(LogTopic).where(LogTopic.user_id == user.id, LogTopic.log_id == entry.id))
    for tid in topic_ids:
        db.add(LogTopic(user_id=user.id, log_id=entry.id, topic_id=tid))
    db.commit()
    return get(db, user, s.id)


def remove(db: DB, user: User, session_id) -> None:
    s = owned(db, Session, user, session_id)
    db.delete(s)
    db.commit()


def add_goal(db: DB, user: User, session_id, data: GoalIn) -> dict:
    plans.ensure_room(db, user)                   # storage limit (app/plans.py)
    s = owned(db, Session, user, session_id)
    count = db.scalar(select(func.count()).select_from(Goal).where(Goal.user_id == user.id, Goal.session_id == s.id))
    if count >= MAX_GOALS:
        raise Invalid(f"A session can have at most {MAX_GOALS} goals.")
    last = db.scalar(select(func.max(Goal.position)).where(Goal.user_id == user.id, Goal.session_id == s.id))
    db.add(Goal(user_id=user.id, session_id=s.id, position=(last if last is not None else -1) + 1, text=data.text))
    db.commit()
    return get(db, user, s.id)


def update_goal(db: DB, user: User, goal_id, patch: GoalPatch) -> dict:
    g = owned(db, Goal, user, goal_id)
    fields = patch.model_dump(exclude_unset=True)
    if fields.get("text") is not None:
        g.text = fields["text"]
    if fields.get("done") is not None:
        g.done_at = (g.done_at or now()) if fields["done"] else None
        if fields["done"]:
            g.stuck = False
    if fields.get("stuck") is not None:
        g.stuck = fields["stuck"]
    db.commit()
    return get(db, user, g.session_id)


def remove_goal(db: DB, user: User, goal_id) -> dict:
    g = owned(db, Goal, user, goal_id)
    sid = g.session_id
    db.delete(g)
    db.commit()
    return get(db, user, sid)


MAX_INTERVALS = 200                                   # a 12-hour day of 2-minute rounds is ~180


def record_interval(db: DB, user: User, session_id, data: IntervalIn) -> dict:
    """The timer reports each focus/break period when it ends."""
    s = owned(db, Session, user, session_id)
    start, end, t = data.started_at, data.ended_at, now()
    if start.tzinfo is None or end.tzinfo is None:
        raise Invalid("Times need a timezone.")
    if end < start or end - start > timedelta(hours=4):
        raise Invalid("That interval's length isn't possible.")
    if end > t + timedelta(minutes=2) or start < t - timedelta(days=2):
        raise Invalid("That interval is outside the allowed time window.")
    count = db.scalar(select(func.count()).select_from(Interval)
                      .where(Interval.user_id == user.id, Interval.session_id == s.id)) or 0
    if count >= MAX_INTERVALS:
        raise Invalid("This session already has as many focus and break periods as it can hold.")
    db.add(Interval(user_id=user.id, session_id=s.id, kind=data.kind, started_at=start, ended_at=end,
                    completed=data.completed))
    if s.status == "planned":
        s.status = "active"
        s.started_at = s.started_at or start
    db.commit()
    return get(db, user, s.id)
