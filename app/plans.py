"""Plans: how much each user may store. An admin picks the plan on the invite and can change it later.

Text (everything a user writes) is cheap; files will be the expensive part, so each plan already has a
file allowance (0 for now: uploads aren't built yet).
"""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session as DB

from app.models import PLAN, User
from app.services.common import Invalid


@dataclass(frozen=True)
class Plan:
    key: str
    label: str
    text_mb: int
    files_mb: int


PLANS = {
    "basic": Plan("basic", "Basic", text_mb=20, files_mb=0),
    "plus": Plan("plus", "Plus", text_mb=100, files_mb=0),
}
assert set(PLANS) == set(PLAN)
MB = 1024 * 1024


def of(user: User) -> Plan:
    return PLANS.get(user.plan, PLANS["basic"])


# Everything a user stores counts: every row of every table with a user_id, measured as Postgres's text form of
# the row. (Counting only notes and log entries left papers, courses and the rest unlimited.)
_NOT_CONTENT = {"oauth_codes", "oauth_grants", "invites"}


def text_bytes(db: DB, user: User) -> int:
    """Bytes of everything the user has stored."""
    from app.models import Base
    total = 0
    for table in Base.metadata.sorted_tables:
        if "user_id" not in table.c or table.name in _NOT_CONTENT:
            continue
        # Table names come from our own models, never from input.
        total += db.execute(text(f"SELECT coalesce(sum(octet_length(t::text)), 0) FROM {table.name} t "  # noqa: S608  # nosec B608
                                 "WHERE t.user_id = :uid"), {"uid": user.id}).scalar_one()
    return int(total)


def ensure_room(db: DB, user: User) -> None:
    """Refuse new content once the account is over its plan (every field has its own length limit, so one save
    can overshoot by at most a little). Notes and log entries are checked exactly with check_text."""
    used, limit = text_bytes(db, user), of(user).text_mb * MB
    if used > limit:
        raise Invalid(f"Storage is full: {used / MB:.1f} MB of {of(user).text_mb} MB used ({of(user).label} plan). "
                      "Delete something first, or ask the admin for more space.")


def usage(db: DB, user: User) -> dict:
    p = of(user)
    used = text_bytes(db, user)
    # Small amounts in KB, so two short notes don't read as "0 MB used".
    label = f"{round(used / MB, 1):g} MB" if used >= MB / 10 else f"{-(-used // 1024)} KB"
    return {"plan": p.key, "plan_label": p.label, "text_used_mb": round(used / MB, 2), "text_used_label": label,
            "text_limit_mb": p.text_mb,
            "text_used_pct": min(100, round(100 * used / (p.text_mb * MB), 1)), "files_limit_mb": p.files_mb}


def check_text(db: DB, user: User, before: int) -> None:
    """Call after flushing a change. Growing past the limit is refused; shrinking is always fine."""
    after = text_bytes(db, user)
    limit = of(user).text_mb * MB
    if after > before and after > limit:
        raise Invalid(f"Storage is full: {after / MB:.1f} MB of {of(user).text_mb} MB used ({of(user).label} plan). "
                      "Shorten or delete notes, or ask the admin for more space.")
