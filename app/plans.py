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

# Tables holding a blob. Postgres's text form of a blob is its hex, twice its real size, and casting it on
# every save is the expensive part — so the blob is left out of the row cast and a column holding its real
# byte count is added instead. Each entry is table name -> (blob column, byte-count column).
_SIZED: dict[str, tuple[str, str]] = {}


def _table_bytes(table) -> str:
    """One SELECT that measures what this table holds for :uid."""
    sized = _SIZED.get(table.name)
    if sized is None:
        measured = "octet_length(t::text)"
    else:
        blob, counted = sized
        rest = ", ".join(f"t.{c.name}" for c in table.c if c.name != blob)
        measured = f"octet_length(ROW({rest})::text) + coalesce(t.{counted}, 0)"
    return f"SELECT coalesce(sum({measured}), 0) FROM {table.name} t WHERE t.user_id = :uid"  # noqa: S608 - our own model names only, the user id is bound  # nosec B608


def text_bytes(db: DB, user: User) -> int:
    """Bytes of everything the user has stored, in one round trip.

    One query, not one per table: records.save measures this twice for text-heavy kinds, so the cost is paid
    on every write and grows with the number of tables.
    """
    from app.models import Base
    parts = [_table_bytes(t) for t in Base.metadata.sorted_tables
             if "user_id" in t.c and t.name not in _NOT_CONTENT]
    query = " UNION ALL ".join(f"({p})" for p in parts)
    total = f"SELECT coalesce(sum(x), 0) FROM ({query}) AS per_table(x)"  # noqa: S608 - built from _table_bytes, our own model names only  # nosec B608
    return int(db.execute(text(total), {"uid": user.id}).scalar_one())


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
