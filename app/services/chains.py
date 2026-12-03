"""Chains: targets the user keeps day after day or week after week ("don't break the chain").

What counts, per day in the user's timezone:
- focus minutes: real timer focus (intervals) + minutes of log entries that aren't from a timer session
  (e.g. a lecture Claude logged). Nothing is counted twice.
- active day: a day with at least one minute of that.
- sessions done: sessions finished that day.
Weeks start on Monday. The current day/week is never "broken" yet: it is still open.
"""

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DB

from app.models import Interval, LogEntry, Session, Target, User
from app.services.common import today, tz

SHOW = {"day": 28, "week": 12}          # links drawn
HISTORY = {"day": 400, "week": 104}     # how far back "best chain" looks


def describe(t) -> str:
    n = t.amount
    per = "a day" if t.period == "day" else "a week"
    if t.kind == "focus_minutes":
        amount = f"{n / 60:g} hours" if n >= 120 and n % 30 == 0 else f"{n} minutes"
        return f"Focus {amount} {per}"
    if t.kind == "active_days":
        return f"Study on {n} day{'s' if n != 1 else ''} a week"
    return f"Finish {n} session{'s' if n != 1 else ''} {per}"


def unit(t, value: float) -> str:
    if t.kind == "focus_minutes":
        return f"{value / 60:.1f} of {t.amount / 60:g} hours" if t.amount >= 120 else f"{value:g} of {t.amount} minutes"
    if t.kind == "active_days":
        return f"{value:g} of {t.amount} days"
    return f"{value:g} of {t.amount} sessions"


def daily(db: DB, user: User, start: date, end: date) -> dict[date, dict]:
    """Per local day: focus minutes and finished sessions."""
    zone = str(tz(user))
    iday = func.date(func.timezone(zone, Interval.started_at))
    focus = dict(db.execute(
        select(iday, func.sum(func.extract("epoch", Interval.ended_at - Interval.started_at)))
        .where(Interval.user_id == user.id, Interval.kind == "focus", iday >= start, iday <= end).group_by(iday)).all())
    logged = dict(db.execute(
        select(LogEntry.occurred_on, func.sum(LogEntry.minutes))
        .where(LogEntry.user_id == user.id, LogEntry.session_id.is_(None), LogEntry.occurred_on >= start,
               LogEntry.occurred_on <= end).group_by(LogEntry.occurred_on)).all())
    sday = func.date(func.timezone(zone, Session.finished_at))
    done = dict(db.execute(
        select(sday, func.count()).where(Session.user_id == user.id, Session.status == "done", sday >= start, sday <= end)
        .group_by(sday)).all())
    out = {}
    for i in range((end - start).days + 1):
        d = start + timedelta(days=i)
        minutes = round(float(focus.get(d) or 0) / 60) + int(logged.get(d) or 0)
        out[d] = {"minutes": minutes, "sessions": int(done.get(d) or 0)}
    return out


def _period_start(d: date, period: str) -> date:
    return d if period == "day" else d - timedelta(days=d.weekday())


def _value(t, days: dict, start: date, end: date) -> float:
    span = [days[start + timedelta(days=i)] for i in range((end - start).days + 1) if start + timedelta(days=i) in days]
    if t.kind == "focus_minutes":
        return sum(x["minutes"] for x in span)
    if t.kind == "active_days":
        return sum(1 for x in span if x["minutes"] > 0)
    return sum(x["sessions"] for x in span)


def chain(db: DB, user: User, t: Target, days: dict | None = None) -> dict:
    now = today(user)
    step = timedelta(days=1 if t.period == "day" else 7)
    first = _period_start(max(t.starts_on, now - timedelta(days=HISTORY["day"] if t.period == "day" else HISTORY["week"] * 7)), t.period)
    current = _period_start(now, t.period)
    if days is None:
        days = daily(db, user, first, now)
    links, p = [], first
    while p <= current:
        end = p + step - timedelta(days=1)
        value = _value(t, days, max(p, t.starts_on), min(end, now))
        is_current = p == current
        links.append({"start": p.isoformat(), "end": end.isoformat(), "value": value, "met": value >= t.amount,
                      "current": is_current, "label": unit(t, value)})
        p += step

    # streak: the open period counts once it's met; otherwise the chain is still alive until it ends
    streak, best, run = 0, 0, 0
    for link in links:
        if link["met"]:
            run += 1
        elif not link["current"]:
            run = 0
        best = max(best, run)
    for link in reversed(links):
        if link["met"]:
            streak += 1
        elif link["current"]:
            continue
        else:
            break
    now_link = links[-1]
    return {"id": str(t.id), "title": describe(t), "kind": t.kind, "period": t.period, "amount": t.amount,
            "starts_on": t.starts_on.isoformat(), "streak": streak, "best": best,
            "unit": "day" if t.period == "day" else "week",
            "progress": now_link["label"], "progress_pct": min(100, round(100 * now_link["value"] / t.amount)),
            "met_now": now_link["met"], "links": links[-SHOW[t.period]:]}


def chains(db: DB, user: User) -> list[dict]:
    targets = db.scalars(select(Target).where(Target.user_id == user.id, Target.archived.is_(False))
                         .order_by(Target.created_at)).all()
    if not targets:
        return []
    now = today(user)
    earliest = min(_period_start(max(t.starts_on, now - timedelta(days=HISTORY["week"] * 7)), t.period) for t in targets)
    days = daily(db, user, earliest, now)
    return [chain(db, user, t, days) for t in targets]
