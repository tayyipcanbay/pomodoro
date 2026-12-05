"""Career tracks: the one to three directions the user is applying in, each with its own preferences.

The limit itself lives with the write path (records._track_rules), so one rule has one home. This module
reads them.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session as DB

from app.models import CareerTrack, User
from app.services.common import iso, num, owned


def as_dict(t: CareerTrack) -> dict:
    return {
        "id": str(t.id), "name": t.name, "position": t.position, "archived": t.archived,
        "roles": t.roles, "fields": t.fields, "seniority": t.seniority, "locations": t.locations or [],
        "remote": t.remote, "earliest_start": iso(t.earliest_start), "latest_start": iso(t.latest_start),
        "salary_min": num(t.salary_min), "salary_max": num(t.salary_max),
        "salary_currency": t.salary_currency, "salary_period": t.salary_period,
        "work_permit": t.work_permit, "languages": t.languages or [],
        "company_types": t.company_types or [], "notes": t.notes,
    }


def listing(db: DB, user: User, include_archived: bool = True) -> list[dict]:
    q = select(CareerTrack).where(CareerTrack.user_id == user.id)
    if not include_archived:
        q = q.where(CareerTrack.archived.is_(False))
    rows = db.scalars(q.order_by(CareerTrack.archived, CareerTrack.position, CareerTrack.name)).all()
    return [as_dict(t) for t in rows]


def detail(db: DB, user: User, track_id) -> dict:
    return as_dict(owned(db, CareerTrack, user, track_id))


def missing_preferences(db: DB, user: User) -> list[dict]:
    """Tracks with nothing said about where, when or how much — what the preferences skill should ask about.

    Named per track, so the answer is actionable rather than a count.
    """
    out = []
    for t in db.scalars(select(CareerTrack).where(CareerTrack.user_id == user.id, CareerTrack.archived.is_(False))
                        .order_by(CareerTrack.position, CareerTrack.name)):
        gaps = [label for label, filled in (
            ("roles", bool(t.roles)),
            ("locations or remote", bool(t.locations) or bool(t.remote)),
            ("start date", bool(t.earliest_start or t.latest_start)),
            ("salary range", t.salary_min is not None or t.salary_max is not None),
            ("work permit", bool(t.work_permit)),
            ("languages", bool(t.languages)),
        ) if not filled]
        if gaps:
            out.append({"id": str(t.id), "name": t.name, "missing": gaps})
    return out
