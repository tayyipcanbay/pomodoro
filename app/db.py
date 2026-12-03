"""Database engine and one SQLAlchemy session per request (flask.g.db)."""

from flask import Flask, g
from sqlalchemy import create_engine, event, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

SessionLocal = sessionmaker(expire_on_commit=False)
engine: Engine | None = None


def normalize_url(url: str) -> str:
    """Neon gives postgresql://…; SQLAlchemy needs the psycopg 3 driver named.
    Also drops quotes around the value (docker --env-file keeps them)."""
    url = (url or "").strip()
    if len(url) >= 2 and url[0] == url[-1] and url[0] in "\"'":
        url = url[1:-1].strip()
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    if url.startswith("postgresql+psycopg://"):
        return url
    # Never echo the value: it contains the database password.
    raise RuntimeError("DATABASE_URL must start with postgresql:// (check for typos or a wrong variable name)")


def make_engine(url: str) -> Engine:
    return create_engine(
        normalize_url(url),
        pool_pre_ping=True,   # Neon scales to zero; check the connection before use
        pool_size=3,
        max_overflow=2,
        pool_recycle=240,     # drop connections before Neon's 5-minute idle suspend
        # Neon's pooled endpoint is PgBouncer in transaction mode: no server-side prepared statements.
        connect_args={"prepare_threshold": None},
    )


def init_app(app: Flask) -> None:
    global engine
    engine = make_engine(app.config["DATABASE_URL"])
    SessionLocal.configure(bind=engine)

    @app.teardown_appcontext
    def close_session(exc):
        s = g.pop("db", None)
        if s is not None:
            if exc is not None:
                s.rollback()
            s.close()


def get_db() -> Session:
    if "db" not in g:
        g.db = SessionLocal()
    return g.db


# ---------- change counter for live pages ----------
# Every commit that changes a user's rows bumps users.data_version once. Open pages poll /api/changes and
# refresh when the number moves (e.g. Claude planned a session while the Today page is open).
# The bump is the last statement before COMMIT, so the users row is locked only for that moment.

_NOT_USER_DATA = {"users", "invites", "oauth_clients", "oauth_codes", "oauth_grants"}


@event.listens_for(Session, "before_flush")
def _note_changed_users(session, flush_context, instances):
    touched = session.info.setdefault("touched_users", set())
    for obj in (*session.new, *session.deleted, *session.dirty):
        if getattr(obj, "__tablename__", None) in _NOT_USER_DATA:
            continue
        uid = getattr(obj, "user_id", None)
        if uid is not None and (obj in session.new or obj in session.deleted or session.is_modified(obj)):
            touched.add(uid)


@event.listens_for(Session, "before_commit")
def _bump_data_version(session):
    session.flush()
    ids = session.info.pop("touched_users", None)
    if ids:
        from app.models import User
        session.execute(update(User).where(User.id.in_(ids)).values(data_version=User.data_version + 1)
                        .execution_options(synchronize_session=False))


@event.listens_for(Session, "after_rollback")
def _forget_changes(session):
    session.info.pop("touched_users", None)
