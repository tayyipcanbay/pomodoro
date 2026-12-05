"""Database tables.

Rules:
- Every table that holds someone's data has user_id.
- Links between a user's rows use composite foreign keys (user_id, x_id) → x(user_id, id),
  so the database itself refuses a link to another user's row.
- Choice fields are plain text with CHECK constraints (easy to read, easy to extend in a migration).
"""

import uuid
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import (
    ARRAY, BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index,
    Integer, MetaData, Numeric, SmallInteger, String, Text, Time, UniqueConstraint, Uuid, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def one_of(column: str, values: tuple[str, ...], nullable: bool = False) -> CheckConstraint:
    allowed = ", ".join(f"'{v}'" for v in values)
    cond = f"{column} IN ({allowed})"
    if nullable:
        cond = f"{column} IS NULL OR {cond}"
    return CheckConstraint(cond, name=column)


def owned_fk(column: str, table: str, on_delete: str) -> ForeignKeyConstraint:
    """(user_id, column) → table(user_id, id). on_delete: CASCADE or SET NULL (only this column)."""
    action = f"SET NULL ({column})" if on_delete == "SET NULL" else on_delete
    return ForeignKeyConstraint(["user_id", column], [f"{table}.user_id", f"{table}.id"], ondelete=action)


def not_both(a: str = "course_id", b: str = "project_id") -> CheckConstraint:
    return CheckConstraint(f"{a} IS NULL OR {b} IS NULL", name="course_or_project")


# ---------- choices ----------

GRADE_SCALES = ("de_1_5", "us_4", "percent", "custom")
COURSE_STATUS = ("planned", "active", "exam_registered", "passed", "failed", "dropped")
COURSE_MODE = ("attend", "self_study", "team_project", "research", "admin")
EXAM_TYPE = ("written", "oral", "project", "presentation", "coursework", "unknown")
LEVEL = ("low", "medium", "high")
PROJECT_KIND = ("research", "thesis", "paper", "grant", "other")
PROJECT_STATUS = ("idea", "active", "paused", "done", "dropped")
MILESTONE_STATUS = ("planned", "in_progress", "done", "dropped")
PAPER_STATUS = ("to_read", "reading", "read", "skipped")
EXPERIMENT_STATUS = ("planned", "running", "done", "failed", "abandoned")
SESSION_STATUS = ("planned", "active", "done", "skipped")
SESSION_SOURCE = ("web", "claude")
INTERVAL_KIND = ("focus", "break", "long_break")
LOG_TYPE = ("notes", "exercise", "mock_exam", "review", "lecture", "reading", "meeting",
            "experiment", "writing", "decision", "milestone", "project_work", "focus", "other")
LOG_STATUS = ("in_progress", "done", "blocked")
DEADLINE_TYPE = ("exam", "exam_registration", "submission", "presentation", "meeting", "admin", "term", "other")
DEADLINE_STATUS = ("todo", "in_progress", "done", "missed")
NOTE_KIND = ("lecture", "exercise", "research", "meeting", "other")
PLAN = ("basic", "plus")
TARGET_KIND = ("focus_minutes", "active_days", "sessions_done")
TARGET_PERIOD = ("day", "week")
NOTE_STATUS = ("draft", "reviewed")
# Career. Entry types are RenderCV's (https://docs.rendercv.com): a section holds entries of one type.
CAREER_ENTRY_TYPE = ("education", "experience", "normal", "publication", "one_line", "bullet", "text")
# hidden never reaches a generated CV; ask only with the user's OK for that application.
CAREER_VISIBILITY = ("always", "ask", "hidden")
REMOTE_PREF = ("onsite", "hybrid", "remote", "any")
SALARY_PERIOD = ("year", "month", "week", "day", "hour")
APPLICATION_TYPE = ("job", "internship", "working_student", "phd", "master", "bachelor", "scholarship",
                    "fellowship", "other")
# The normal path is saved → preparing → applied → in_review → assessment → interview → offer → one of the
# four closed states below. Any transition is allowed; this is the usual order, not a state machine.
APPLICATION_STATUS = ("saved", "preparing", "applied", "in_review", "assessment", "interview", "offer",
                      "accepted", "rejected", "withdrawn", "expired")
APPLICATION_CLOSED_STATUS = ("accepted", "rejected", "withdrawn", "expired")
APPLICATION_CONTACT_ROLE = ("recruiter", "hiring_manager", "supervisor", "admissions", "referee", "other")
APPLICATION_EVENT_SOURCE = ("web", "claude", "import")


# ---------- shared column sets ----------

class Stamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Owned(Stamped):
    """A user's row: own id, user_id, and a (user_id, id) key other tables can point to."""
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)

    @declared_attr
    def user_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))  # the (user_id, id) key indexes it


def owner_key() -> UniqueConstraint:
    return UniqueConstraint("user_id", "id")


# ---------- account ----------

class User(Base):
    __tablename__ = "users"
    __table_args__ = (one_of("plan", PLAN),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # Google's stable account ID ("sub"). Emails can change; this can't.
    google_sub: Mapped[str] = mapped_column(String(255), unique=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Berlin")
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    # Bump to log this user out on every device.
    session_epoch: Mapped[int] = mapped_column(Integer, default=0)
    # Storage limits come from the plan (app/plans.py). Set by the invite, changed by an admin.
    plan: Mapped[str] = mapped_column(String(20), default="basic", server_default="basic")
    # Bumped (in app/db.py) whenever any of this user's rows change, so open pages know to refresh.
    data_version: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    # Small view choices that follow the user across devices, e.g. {"study_view": "tree"}.
    ui_prefs: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Invite(Base):
    """Single-use sign-up code. Only its SHA-256 hash is stored."""
    __tablename__ = "invites"
    __table_args__ = (one_of("plan", PLAN),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    plan: Mapped[str] = mapped_column(String(20), default="basic", server_default="basic")


class Profile(Stamped, Base):
    """What Claude should know about this user's studies. One per user."""
    __tablename__ = "profiles"
    __table_args__ = (
        one_of("grade_scale", GRADE_SCALES),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    institution: Mapped[str] = mapped_column(String(200), default="")
    programme: Mapped[str] = mapped_column(String(200), default="")
    total_credits: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    grade_scale: Mapped[str] = mapped_column(String(20), default="de_1_5")
    passing_grade: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    gpa_target: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    context: Mapped[str] = mapped_column(Text, default="")   # Markdown: rules, goals, anything Claude should know


# ---------- study ----------

class Term(Owned, Base):
    __tablename__ = "terms"
    __table_args__ = (owner_key(), UniqueConstraint("user_id", "name"))

    name: Mapped[str] = mapped_column(String(60))
    starts_on: Mapped[date | None] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    lectures_start: Mapped[date | None] = mapped_column(Date)
    lectures_end: Mapped[date | None] = mapped_column(Date)
    break_start: Mapped[date | None] = mapped_column(Date)
    break_end: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, default="")


class Requirement(Owned, Base):
    """A block of the curriculum, e.g. 'Spec III – Math, 18 CP'."""
    __tablename__ = "requirements"
    __table_args__ = (owner_key(), UniqueConstraint("user_id", "name"),
                      CheckConstraint("required_credits >= 0", name="required_credits"))

    name: Mapped[str] = mapped_column(String(120))
    required_credits: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=0)
    position: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")


class Course(Owned, Base):
    __tablename__ = "courses"
    __table_args__ = (
        owner_key(),
        owned_fk("term_id", "terms", "SET NULL"),
        owned_fk("requirement_id", "requirements", "SET NULL"),
        one_of("status", COURSE_STATUS),
        one_of("mode", COURSE_MODE, nullable=True),
        one_of("exam_type", EXAM_TYPE, nullable=True),
        one_of("risk", LEVEL, nullable=True),
        CheckConstraint("credits IS NULL OR credits >= 0", name="credits"),
        CheckConstraint("attempt >= 1", name="attempt"),
    )

    term_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    requirement_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(60), default="")
    credits: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    status: Mapped[str] = mapped_column(String(20), default="planned")
    mode: Mapped[str | None] = mapped_column(String(20))
    exam_type: Mapped[str | None] = mapped_column(String(20))
    exam_date: Mapped[date | None] = mapped_column(Date)
    grade: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    counts_for_gpa: Mapped[bool] = mapped_column(Boolean, default=True)
    attempt: Mapped[int] = mapped_column(SmallInteger, default=1)
    risk: Mapped[str | None] = mapped_column(String(10))
    lecturer: Mapped[str] = mapped_column(String(200), default="")
    materials_url: Mapped[str] = mapped_column(Text, default="")
    color: Mapped[str] = mapped_column(String(9), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


class Topic(Owned, Base):
    __tablename__ = "topics"
    __table_args__ = (
        owner_key(),
        owned_fk("course_id", "courses", "CASCADE"),
        one_of("exam_weight", LEVEL, nullable=True),
        CheckConstraint("mastery BETWEEN 0 AND 3", name="mastery"),
        Index(None, "user_id", "next_review"),
    )

    course_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(300))
    week: Mapped[int | None] = mapped_column(SmallInteger)
    exam_weight: Mapped[str | None] = mapped_column(String(10))
    mastery: Mapped[int] = mapped_column(SmallInteger, default=0)
    last_reviewed: Mapped[date | None] = mapped_column(Date)
    next_review: Mapped[date | None] = mapped_column(Date)
    weak_points: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(Text, default="")
    position: Mapped[int] = mapped_column(Integer, default=0)


# ---------- research ----------

class Project(Owned, Base):
    __tablename__ = "projects"
    __table_args__ = (
        owner_key(),
        owned_fk("course_id", "courses", "SET NULL"),
        one_of("kind", PROJECT_KIND),
        one_of("status", PROJECT_STATUS),
    )

    course_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20), default="research")
    status: Mapped[str] = mapped_column(String(20), default="active")
    question: Mapped[str] = mapped_column(Text, default="")
    supervisor: Mapped[str] = mapped_column(String(200), default="")
    collaborators: Mapped[str] = mapped_column(Text, default="")
    starts_on: Mapped[date | None] = mapped_column(Date)
    target_on: Mapped[date | None] = mapped_column(Date)
    links: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))


class Milestone(Owned, Base):
    __tablename__ = "milestones"
    __table_args__ = (
        owner_key(),
        owned_fk("project_id", "projects", "CASCADE"),
        one_of("status", MILESTONE_STATUS),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    target_on: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="planned")
    done_on: Mapped[date | None] = mapped_column(Date)


class Paper(Owned, Base):
    __tablename__ = "papers"
    __table_args__ = (
        owner_key(),
        one_of("status", PAPER_STATUS),
        CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 5", name="rating"),
    )

    title: Mapped[str] = mapped_column(Text)
    authors: Mapped[str] = mapped_column(Text, default="")
    year: Mapped[int | None] = mapped_column(SmallInteger)
    venue: Mapped[str] = mapped_column(String(300), default="")
    url: Mapped[str] = mapped_column(Text, default="")
    doi: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(20), default="to_read")
    rating: Mapped[int | None] = mapped_column(SmallInteger)
    summary: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list, server_default=text("'{}'"))


class ProjectPaper(Base):
    __tablename__ = "project_papers"
    __table_args__ = (
        owned_fk("project_id", "projects", "CASCADE"),
        owned_fk("paper_id", "papers", "CASCADE"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    paper_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    why_relevant: Mapped[str] = mapped_column(Text, default="")


class Experiment(Owned, Base):
    __tablename__ = "experiments"
    __table_args__ = (
        owner_key(),
        owned_fk("project_id", "projects", "CASCADE"),
        one_of("status", EXPERIMENT_STATUS),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(300))
    hypothesis: Mapped[str] = mapped_column(Text, default="")
    setup: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="planned")
    result: Mapped[str] = mapped_column(Text, default="")
    results_url: Mapped[str] = mapped_column(Text, default="")
    started_on: Mapped[date | None] = mapped_column(Date)
    finished_on: Mapped[date | None] = mapped_column(Date)


# ---------- shared: work, log, dates, notes ----------

class Session(Owned, Base):
    """A planned block of focused work, run with the timer."""
    __tablename__ = "sessions"
    __table_args__ = (
        owner_key(),
        owned_fk("course_id", "courses", "SET NULL"),
        owned_fk("project_id", "projects", "SET NULL"),
        not_both(),
        one_of("status", SESSION_STATUS),
        one_of("source", SESSION_SOURCE),
        CheckConstraint("focus_min BETWEEN 1 AND 180", name="focus_min"),
        CheckConstraint("break_min BETWEEN 1 AND 60", name="break_min"),
        CheckConstraint("long_break_min BETWEEN 1 AND 60", name="long_break_min"),
        CheckConstraint("long_break_every BETWEEN 1 AND 12", name="long_break_every"),
        CheckConstraint("rounds BETWEEN 1 AND 20", name="rounds"),
        CheckConstraint("rounds_done BETWEEN 0 AND rounds", name="rounds_done"),
        Index(None, "user_id", "planned_on"),
    )

    course_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(300))
    planned_on: Mapped[date] = mapped_column(Date)
    position: Mapped[int] = mapped_column(Integer, default=0)
    focus_min: Mapped[int] = mapped_column(SmallInteger, default=25)
    break_min: Mapped[int] = mapped_column(SmallInteger, default=5)
    long_break_min: Mapped[int] = mapped_column(SmallInteger, default=15)
    long_break_every: Mapped[int] = mapped_column(SmallInteger, default=4)
    rounds: Mapped[int] = mapped_column(SmallInteger, default=4)
    rounds_done: Mapped[int] = mapped_column(SmallInteger, default=0)
    open_ended: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(String(20), default="planned")
    notes: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(10), default="web")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Goal(Owned, Base):
    __tablename__ = "goals"
    __table_args__ = (
        owner_key(),
        owned_fk("session_id", "sessions", "CASCADE"),
    )

    session_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(String(500))
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stuck: Mapped[bool] = mapped_column(Boolean, default=False)


class Interval(Owned, Base):
    """One focus or break period, as it really happened."""
    __tablename__ = "intervals"
    __table_args__ = (
        owner_key(),
        owned_fk("session_id", "sessions", "CASCADE"),
        one_of("kind", INTERVAL_KIND),
        CheckConstraint("ended_at >= started_at", name="order"),
        Index(None, "user_id", "started_at"),
    )

    session_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    kind: Mapped[str] = mapped_column(String(12))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed: Mapped[bool] = mapped_column(Boolean, default=False)


class LogEntry(Owned, Base):
    """What was actually done. Study log and project log in one."""
    __tablename__ = "log_entries"
    __table_args__ = (
        owner_key(),
        owned_fk("course_id", "courses", "SET NULL"),
        owned_fk("project_id", "projects", "SET NULL"),
        owned_fk("session_id", "sessions", "SET NULL"),
        owned_fk("experiment_id", "experiments", "SET NULL"),
        not_both(),
        UniqueConstraint("session_id"),
        one_of("type", LOG_TYPE),
        one_of("status", LOG_STATUS, nullable=True),
        CheckConstraint("minutes IS NULL OR minutes >= 0", name="minutes"),
        CheckConstraint("score_pct IS NULL OR score_pct BETWEEN 0 AND 100", name="score_pct"),
        Index(None, "user_id", "occurred_on"),
    )

    course_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    session_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    experiment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    occurred_on: Mapped[date] = mapped_column(Date)
    title: Mapped[str] = mapped_column(String(300))
    type: Mapped[str] = mapped_column(String(20), default="other")
    minutes: Mapped[int | None] = mapped_column(Integer)
    score_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    takeaways: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    next_actions: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str | None] = mapped_column(String(20))
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)


class Deadline(Owned, Base):
    __tablename__ = "deadlines"
    __table_args__ = (
        owner_key(),
        owned_fk("course_id", "courses", "SET NULL"),
        owned_fk("project_id", "projects", "SET NULL"),
        not_both(),
        one_of("type", DEADLINE_TYPE),
        one_of("status", DEADLINE_STATUS),
        Index(None, "user_id", "due_on"),
    )

    course_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(300))
    type: Mapped[str] = mapped_column(String(20), default="other")
    due_on: Mapped[date] = mapped_column(Date)
    due_time: Mapped[time | None] = mapped_column(Time)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="todo")
    notes: Mapped[str] = mapped_column(Text, default="")
    calendar_event_id: Mapped[str] = mapped_column(String(200), default="")


class Note(Owned, Base):
    """Lecture notes and research notes. Body is Markdown."""
    __tablename__ = "notes"
    __table_args__ = (
        owner_key(),
        owned_fk("course_id", "courses", "CASCADE"),
        owned_fk("project_id", "projects", "CASCADE"),
        not_both(),
        one_of("kind", NOTE_KIND),
        one_of("status", NOTE_STATUS),
    )

    course_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20), default="lecture")
    number: Mapped[int | None] = mapped_column(SmallInteger)
    note_date: Mapped[date | None] = mapped_column(Date)
    source_url: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="draft")
    body: Mapped[str] = mapped_column(Text, default="")


# ---------- topic links (many-to-many) ----------

def _topic_link(name: str, left: str, left_table: str):
    return type(name, (Base,), {
        "__tablename__": f"{left.removesuffix('_id')}_topics",
        "__table_args__": (
            owned_fk(left, left_table, "CASCADE"),
            owned_fk("topic_id", "topics", "CASCADE"),
        ),
        "user_id": mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE")),
        left: mapped_column(Uuid, primary_key=True),
        "topic_id": mapped_column(Uuid, primary_key=True, index=True),
        "__annotations__": {"user_id": Mapped[uuid.UUID], left: Mapped[uuid.UUID], "topic_id": Mapped[uuid.UUID]},
    })


SessionTopic = _topic_link("SessionTopic", "session_id", "sessions")
LogTopic = _topic_link("LogTopic", "log_id", "log_entries")
NoteTopic = _topic_link("NoteTopic", "note_id", "notes")


# ---------- figures in notes (```tikz blocks, drawn by the figure renderer) ----------

class Figure(Base):
    """One drawn figure, keyed by a hash of its TikZ source (and the renderer version), shared by every note that
    uses the same source. Holds the SVG or, when TeX refused it, the error. Rows no note links to are pruned."""
    __tablename__ = "figures"
    __table_args__ = (
        CheckConstraint("(svg IS NULL) <> (error IS NULL)", name="svg_or_error"),
        Index("ix_figures_created_by_created_at", "created_by", "created_at"),
    )

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    svg: Mapped[str | None] = mapped_column(Text)
    width: Mapped[float | None] = mapped_column(Numeric(8, 2))
    height: Mapped[float | None] = mapped_column(Numeric(8, 2))
    error: Mapped[str | None] = mapped_column(String(400))
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"))   # for the daily limit
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NoteFigure(Base):
    """Which figures a note uses (so unused ones can be pruned)."""
    __tablename__ = "note_figures"
    __table_args__ = (owned_fk("note_id", "notes", "CASCADE"),)

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))
    note_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    figure_key: Mapped[str] = mapped_column(String(64), ForeignKey("figures.key", ondelete="CASCADE"), primary_key=True, index=True)


# ---------- Claude connector (OAuth 2.1; only SHA-256 hashes of codes and tokens are stored) ----------

class OAuthClient(Base):
    """An app that registered itself (RFC 7591), e.g. one Claude connection."""
    __tablename__ = "oauth_clients"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)          # the client_id
    name: Mapped[str] = mapped_column(String(200), default="")
    redirect_uris: Mapped[list[str]] = mapped_column(ARRAY(Text))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OAuthCode(Base):
    """A one-time authorization code, valid for a few minutes."""
    __tablename__ = "oauth_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(64), ForeignKey("oauth_clients.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    redirect_uri: Mapped[str] = mapped_column(Text)
    code_challenge: Mapped[str] = mapped_column(String(128))
    resource: Mapped[str] = mapped_column(Text, default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class OAuthGrant(Base):
    """One connected app for one user. Holds the current access and refresh token (rotated on refresh)."""
    __tablename__ = "oauth_grants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[str] = mapped_column(String(64), ForeignKey("oauth_clients.id", ondelete="CASCADE"), index=True)
    resource: Mapped[str] = mapped_column(Text, default="")
    access_hash: Mapped[str] = mapped_column(String(64), unique=True)
    access_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    refresh_hash: Mapped[str] = mapped_column(String(64), unique=True)
    refresh_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    prev_refresh_hash: Mapped[str | None] = mapped_column(String(64), index=True)   # reuse of this one = stolen token
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------- career ----------

class CareerProfile(Stamped, Base):
    """The user's career background, shaped like a RenderCV CV header. One per user, like Profile.

    No id and no owner_key(): nothing points at this table, the user_id is the key.
    """
    __tablename__ = "career_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200), default="")
    headline: Mapped[str] = mapped_column(String(200), default="")
    summary: Mapped[str] = mapped_column(Text, default="")          # Markdown
    email: Mapped[str] = mapped_column(String(320), default="")     # the address on the CV, not the sign-in one
    phone: Mapped[str] = mapped_column(String(40), default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    website: Mapped[str] = mapped_column(Text, default="")
    socials: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    # What the career tools may read of the study data. All off until the user says otherwise. These bound what
    # the career tools return; they are not a wall around the data (docs/security.md).
    share_courses: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    share_topics: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    share_notes: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    share_projects: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    share_log: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    onboarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CareerSection(Owned, Base):
    """One section of the CV ("Education", "Projects"), holding entries of a single RenderCV entry type."""
    __tablename__ = "career_sections"
    __table_args__ = (
        owner_key(),
        UniqueConstraint("user_id", "name"),
        one_of("entry_type", CAREER_ENTRY_TYPE),
    )

    name: Mapped[str] = mapped_column(String(120))
    entry_type: Mapped[str] = mapped_column(String(20), default="normal")
    position: Mapped[int] = mapped_column(Integer, default=0)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)


class CareerEntry(Owned, Base):
    """One entry in a section. The columns cover what we filter and sort on; the rest is JSON, because
    RenderCV's entry types do not share a field list."""
    __tablename__ = "career_entries"
    __table_args__ = (
        owned_fk("section_id", "career_sections", "CASCADE"),
        one_of("visibility", CAREER_VISIBILITY),
        Index(None, "user_id", "section_id"),
    )

    section_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(300))                 # institution / company / name / label
    subtitle: Mapped[str] = mapped_column(String(300), default="")  # area / position / details
    degree: Mapped[str] = mapped_column(String(60), default="")
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    date_text: Mapped[str] = mapped_column(String(100), default="")  # when a range won't do: "Summer 2025"
    location: Mapped[str] = mapped_column(String(200), default="")
    summary: Mapped[str] = mapped_column(Text, default="")           # Markdown
    highlights: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    extra: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    evidence: Mapped[str] = mapped_column(Text, default="")          # what backs this claim
    visibility: Mapped[str] = mapped_column(String(10), default="always")


class CareerTrack(Owned, Base):
    """One direction the user is applying in, with the preferences that go with it. At most three active."""
    __tablename__ = "career_tracks"
    __table_args__ = (
        owner_key(),
        UniqueConstraint("user_id", "name"),
        one_of("remote", REMOTE_PREF, nullable=True),
        one_of("salary_period", SALARY_PERIOD, nullable=True),
        CheckConstraint("salary_min IS NULL OR salary_min >= 0", name="salary_min"),
        CheckConstraint("salary_max IS NULL OR salary_max >= 0", name="salary_max"),
    )

    name: Mapped[str] = mapped_column(String(120))
    position: Mapped[int] = mapped_column(Integer, default=0)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    roles: Mapped[str] = mapped_column(Text, default="")
    fields: Mapped[str] = mapped_column(Text, default="")
    seniority: Mapped[str] = mapped_column(String(120), default="")
    locations: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    remote: Mapped[str | None] = mapped_column(String(10))
    earliest_start: Mapped[date | None] = mapped_column(Date)
    latest_start: Mapped[date | None] = mapped_column(Date)
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    salary_currency: Mapped[str] = mapped_column(String(3), default="")
    salary_period: Mapped[str | None] = mapped_column(String(10))
    work_permit: Mapped[str] = mapped_column(Text, default="")       # the user's own situation, in their words
    languages: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    company_types: Mapped[list] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    notes: Mapped[str] = mapped_column(Text, default="")


class Application(Owned, Base):
    """One application: a job, internship, working-student role, PhD position, degree programme, scholarship
    or fellowship, all through the one status pipeline (APPLICATION_STATUS).

    `details` holds the fields specific to `type` (app/services/records.py picks the Pydantic model from it);
    everything shared across every type is a real column.
    """
    __tablename__ = "applications"
    __table_args__ = (
        owner_key(),
        owned_fk("track_id", "career_tracks", "SET NULL"),
        one_of("type", APPLICATION_TYPE),
        one_of("status", APPLICATION_STATUS),
        one_of("remote", REMOTE_PREF, nullable=True),
        Index(None, "user_id", "status"),
    )

    track_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    organisation: Mapped[str] = mapped_column(String(300))
    position: Mapped[str] = mapped_column(String(300))
    type: Mapped[str] = mapped_column(String(20), default="other")
    status: Mapped[str] = mapped_column(String(20), default="saved")
    status_changed_on: Mapped[date | None] = mapped_column(Date)   # set in records.py, in the user's own timezone
    location: Mapped[str] = mapped_column(String(200), default="")
    remote: Mapped[str | None] = mapped_column(String(10))
    url: Mapped[str] = mapped_column(Text, default="")
    apply_url: Mapped[str] = mapped_column(Text, default="")
    deadline: Mapped[date | None] = mapped_column(Date)
    applied_on: Mapped[date | None] = mapped_column(Date)
    closed_on: Mapped[date | None] = mapped_column(Date)
    outcome: Mapped[str] = mapped_column(Text, default="")
    is_new: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    notes: Mapped[str] = mapped_column(Text, default="")


class ApplicationEvent(Owned, Base):
    """One status transition, appended whenever applications.status changes. Never edited: the pipeline's
    truth is the application's own status; this is when each transition happened."""
    __tablename__ = "application_events"
    __table_args__ = (
        owner_key(),
        owned_fk("application_id", "applications", "CASCADE"),
        one_of("from_status", APPLICATION_STATUS, nullable=True),
        one_of("to_status", APPLICATION_STATUS),
        one_of("source", APPLICATION_EVENT_SOURCE),
        Index(None, "user_id", "application_id"),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    occurred_on: Mapped[date] = mapped_column(Date)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(10), default="web")


class ApplicationContact(Owned, Base):
    """A person tied to one application: a recruiter, hiring manager, supervisor, admissions office, referee.
    Third-party personal data: never logged, covered by export and account deletion like everything else."""
    __tablename__ = "application_contacts"
    __table_args__ = (
        owner_key(),
        owned_fk("application_id", "applications", "CASCADE"),
        one_of("role", APPLICATION_CONTACT_ROLE),
        Index(None, "user_id", "application_id"),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="other")
    email: Mapped[str] = mapped_column(String(320), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    link: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")


class Target(Owned, Base):
    """A chain to keep: e.g. focus 90 minutes a day, or study on 5 days a week."""
    __tablename__ = "targets"
    __table_args__ = (
        owner_key(),
        one_of("kind", TARGET_KIND),
        one_of("period", TARGET_PERIOD),
        CheckConstraint("amount BETWEEN 1 AND 10000", name="amount_range"),
        CheckConstraint("kind <> 'active_days' OR (period = 'week' AND amount <= 7)", name="active_days_weekly"),
    )

    kind: Mapped[str] = mapped_column(String(20))
    period: Mapped[str] = mapped_column(String(10), default="week")
    amount: Mapped[int] = mapped_column(Integer)
    starts_on: Mapped[date] = mapped_column(Date)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
