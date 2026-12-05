"""Applications: the status pipeline, the board, the stale rule, events and contacts.

The status pipeline's truth is Application.status; app/services/records.py appends an ApplicationEvent and
stamps status_changed_on/applied_on/closed_on whenever status changes (both from the website and the
connector). This module is read-mostly: the board, one application's detail, and the counts for the overview.
"""

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session as DB

from app.models import APPLICATION_CLOSED_STATUS, Application, ApplicationContact, ApplicationEvent, User
from app.services.common import iso, owned, today

# The normal path, in order, for the board's columns. Closed states are shown separately (CLOSED below).
PIPELINE = ("saved", "preparing", "applied", "in_review", "assessment", "interview", "offer")
STALE_DAYS = 21          # a product constant, not a setting: how long an active application can sit still
DUE_SOON_DAYS = 14


def _is_stale(a: Application, ref: date) -> bool:
    if a.status in APPLICATION_CLOSED_STATUS or a.status_changed_on is None:
        return False
    return (ref - a.status_changed_on).days > STALE_DAYS


def as_dict(a: Application, ref: date | None = None) -> dict:
    ref = ref or a.status_changed_on or date.today()
    return {
        "id": str(a.id), "track_id": str(a.track_id) if a.track_id else None,
        "organisation": a.organisation, "position": a.position, "type": a.type, "status": a.status,
        "status_changed_on": iso(a.status_changed_on), "location": a.location, "remote": a.remote,
        "url": a.url, "apply_url": a.apply_url, "deadline": iso(a.deadline),
        "applied_on": iso(a.applied_on), "closed_on": iso(a.closed_on), "outcome": a.outcome,
        "is_new": a.is_new, "details": a.details or {}, "notes": a.notes,
        "is_closed": a.status in APPLICATION_CLOSED_STATUS, "is_stale": _is_stale(a, ref),
    }


def _rows(db: DB, user: User) -> list[Application]:
    return list(db.scalars(select(Application).where(Application.user_id == user.id)
                           .order_by(Application.deadline.nulls_last(), Application.created_at.desc())))


def board(db: DB, user: User) -> dict:
    """Active applications grouped by status, in pipeline order, and closed ones separately (muted/collapsed
    on the website)."""
    ref = today(user)
    rows = [as_dict(a, ref) for a in _rows(db, user)]
    active = [a for a in rows if not a["is_closed"]]
    closed = [a for a in rows if a["is_closed"]]
    columns = [{"status": s, "applications": [a for a in active if a["status"] == s]} for s in PIPELINE]
    return {"columns": columns, "closed": closed,
            "counts": {"active": len(active), "closed": len(closed),
                      "stale": sum(1 for a in active if a["is_stale"]), "new": sum(1 for a in rows if a["is_new"])}}


def detail(db: DB, user: User, application_id) -> dict:
    a = owned(db, Application, user, application_id)
    events = db.scalars(select(ApplicationEvent).where(ApplicationEvent.user_id == user.id,
                                                        ApplicationEvent.application_id == a.id)
                        .order_by(ApplicationEvent.occurred_on, ApplicationEvent.created_at)).all()
    contacts = db.scalars(select(ApplicationContact).where(ApplicationContact.user_id == user.id,
                                                            ApplicationContact.application_id == a.id)
                          .order_by(ApplicationContact.created_at)).all()
    return {
        "application": as_dict(a, today(user)),
        "events": [{"id": str(e.id), "occurred_on": iso(e.occurred_on), "from_status": e.from_status,
                    "to_status": e.to_status, "note": e.note, "source": e.source} for e in events],
        "contacts": [contact_dict(c) for c in contacts],
    }


def contact_dict(c: ApplicationContact) -> dict:
    return {"id": str(c.id), "application_id": str(c.application_id), "name": c.name, "role": c.role,
            "email": c.email, "phone": c.phone, "link": c.link, "notes": c.notes}


def mark_opened(db: DB, user: User, application_id) -> None:
    """Clears the "new" badge the first time the user opens an application. No-op once it's already clear,
    so visiting the page again doesn't touch updated_at for nothing."""
    a = owned(db, Application, user, application_id)
    if a.is_new:
        a.is_new = False
        db.commit()


def due_soon(db: DB, user: User, days_ahead: int = DUE_SOON_DAYS) -> list[dict]:
    ref = today(user)
    return [as_dict(a, ref) for a in _rows(db, user)
            if a.deadline and a.status not in APPLICATION_CLOSED_STATUS and a.deadline <= ref + timedelta(days=days_ahead)]


def stale(db: DB, user: User) -> list[dict]:
    ref = today(user)
    return [d for d in (as_dict(a, ref) for a in _rows(db, user)) if d["is_stale"]]


def counts_by_status(db: DB, user: User) -> dict:
    ref = today(user)
    rows = [as_dict(a, ref) for a in _rows(db, user)]
    out: dict[str, int] = {}
    for a in rows:
        out[a["status"]] = out.get(a["status"], 0) + 1
    return out
