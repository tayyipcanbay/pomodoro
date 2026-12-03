import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session as DB

from app.models import User


class NotFound(Exception):
    """No such row for this user (also used for other users' rows: we never say which)."""


class Invalid(Exception):
    """The request breaks a rule. .message is written for the user and safe to show."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def parse_id(value) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise NotFound() from None


def owned(db: DB, model, user: User, row_id):
    """The row with this id if it belongs to the user, else NotFound."""
    row = db.scalar(select(model).where(model.id == parse_id(row_id), model.user_id == user.id))
    if row is None:
        raise NotFound()
    return row


def owned_id_or_none(db: DB, model, user: User, row_id):
    return None if row_id in (None, "") else owned(db, model, user, row_id).id


def tz(user: User) -> ZoneInfo:
    try:
        return ZoneInfo(user.timezone or "Europe/Berlin")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Europe/Berlin")


def today(user: User) -> date:
    return datetime.now(tz(user)).date()


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value):
    return value.isoformat() if value is not None else None


def num(value):
    """Decimal → float for JSON, None stays None."""
    return float(value) if value is not None else None
