"""Plans: how much each user may store. An admin picks the plan on the invite and can change it later.

Text (notes, log entries) is cheap; files will be the expensive part, so each plan already has a
file allowance (0 for now: uploads aren't built yet).
"""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DB

from app.models import PLAN, LogEntry, Note, User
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


def text_bytes(db: DB, user: User) -> int:
    """Bytes of the user's long texts: note titles and bodies, log entry bodies and takeaways."""
    notes = db.scalar(select(func.coalesce(func.sum(func.octet_length(Note.body) + func.octet_length(Note.title)), 0))
                      .where(Note.user_id == user.id))
    logs = db.scalar(select(func.coalesce(func.sum(func.octet_length(LogEntry.body) + func.octet_length(LogEntry.takeaways)), 0))
                     .where(LogEntry.user_id == user.id))
    return int(notes) + int(logs)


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
