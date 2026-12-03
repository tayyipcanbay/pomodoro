"""Getting started: five steps a new user goes through, ticked off from their own data."""

from sqlalchemy import exists, select
from sqlalchemy.orm import Session as DB

from app.models import Course, OAuthGrant, Project, Session, Target, User


def steps(db: DB, user: User) -> list[dict]:
    def has(q) -> bool:
        return bool(db.scalar(select(exists(q))))

    return [
        {"key": "connect", "done": has(select(OAuthGrant.id).where(OAuthGrant.user_id == user.id))},
        {"key": "setup", "done": has(select(Course.id).where(Course.user_id == user.id))
                                 or has(select(Project.id).where(Project.user_id == user.id))},
        {"key": "plan", "done": has(select(Session.id).where(Session.user_id == user.id))},
        {"key": "focus", "done": has(select(Session.id).where(Session.user_id == user.id, Session.status == "done"))},
        {"key": "chain", "done": has(select(Target.id).where(Target.user_id == user.id))},
    ]
