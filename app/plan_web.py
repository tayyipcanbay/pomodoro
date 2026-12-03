"""Plan sessions on the website, without Claude: a two-week view, plus forms to add, edit, move and delete.

Everything is stored the same way as Claude's sessions (source "web"), so Claude sees them with get_sessions.
"""

from datetime import date, timedelta

from flask import Blueprint, g, redirect, render_template, request, url_for
from pydantic import ValidationError
from sqlalchemy import select

from app.auth import login_required, safe_next
from app.db import get_db
from app.models import Session
from app.notes_web import _parents, _split_parent
from app.services import sessions as S
from app.services.common import Invalid, NotFound, owned, today

bp = Blueprint("plan", __name__)
DAYS = 14


def _day_label(d: date, now: date) -> str:
    if d == now:
        return "Today"
    if d == now + timedelta(days=1):
        return "Tomorrow"
    return d.strftime("%A %d.%m.")


@bp.get("/plan")
@login_required
def index():
    db = get_db()
    now = today(g.user)
    rows = db.scalars(select(Session).where(
        Session.user_id == g.user.id,
        ((Session.planned_on >= now) & (Session.planned_on < now + timedelta(days=DAYS)))
        | ((Session.planned_on < now) & (Session.planned_on >= now - timedelta(days=DAYS)) & Session.status.in_(("planned", "active"))),
    ).order_by(Session.planned_on, Session.position, Session.created_at)).all()
    items = S.serialize(db, g.user, rows)
    overdue = [x for x in items if x["planned_on"] < now.isoformat()]
    days = []
    for i in range(DAYS):
        d = now + timedelta(days=i)
        days.append({"date": d.isoformat(), "label": _day_label(d, now), "weekend": d.weekday() >= 5,
                     "sessions": [x for x in items if x["planned_on"] == d.isoformat()]})
    ahead = [x for d in days for x in d["sessions"] if x["status"] in ("planned", "active")]
    return render_template("plan.html", days=days, overdue=overdue, ahead=len(ahead),
                           ahead_hours=sum(x["rounds"] * x["focus_min"] for x in ahead) / 60)


# ---------- the session form ----------

def _from_form(f) -> dict:
    course_id, project_id = _split_parent(f.get("parent", ""))
    remove = set(f.getlist("goal_remove"))
    goals = []
    for gid, text in zip(f.getlist("goal_id"), f.getlist("goal_text")):
        if gid in remove or not text.strip():              # ticked "remove", or emptied the text
            goals.append({"id": gid, "text": "-", "remove": True})
        else:
            goals.append({"id": gid, "text": text.strip()})
    goals += [{"text": line.strip()} for line in f.get("new_goals", "").splitlines() if line.strip()]
    return {"title": f.get("title", "").strip(), "planned_on": f.get("planned_on", "").strip() or None,
            "course_id": course_id, "project_id": project_id, "focus_min": f.get("focus_min") or 25,
            "break_min": f.get("break_min") or 5, "rounds": f.get("rounds") or 4,
            "open_ended": bool(f.get("open_ended")),
            "status": f.get("status") if f.get("status") in ("planned", "skipped") else None, "goals": goals}


def _error(e: Exception) -> str:
    if isinstance(e, ValidationError):
        names = {"title": "What", "planned_on": "Day", "focus_min": "Focus minutes", "break_min": "Break minutes",
                 "rounds": "Rounds", "goals": "Goals"}
        first = e.errors()[0]
        field = names.get(str(first["loc"][0]) if first["loc"] else "", "A field")
        return f"{field}: {first['msg'].removeprefix('Value error, ')}."
    if isinstance(e, NotFound):
        return "Something in this form doesn't exist any more (a course, project or goal). Reload and try again."
    return str(e)


def _render(session=None, d=None, error=None, status=200):
    courses, projects = _parents(get_db())
    back = safe_next(request.values.get("next")) or url_for("plan.index")
    return render_template("session_edit.html", s=session, d=d, error=error, courses=courses, projects=projects,
                           back=back), status


def _session_data(x: dict) -> dict:
    parent = f"c:{x['course_id']}" if x["course_id"] else f"p:{x['project_id']}" if x["project_id"] else ""
    return {"title": x["title"], "planned_on": x["planned_on"], "parent": parent, "focus_min": x["focus_min"],
            "break_min": x["break_min"], "rounds": x["rounds"], "open_ended": x["open_ended"],
            "status": x["status"], "goals": x["goals"], "new_goals": ""}


def _echo(form) -> dict:
    """Put the user's input back into the form after an error."""
    remove = set(form.getlist("goal_remove"))
    done = {gid for gid in form.getlist("goal_done")}
    return {"title": form.get("title", ""), "planned_on": form.get("planned_on", ""), "parent": form.get("parent", ""),
            "focus_min": form.get("focus_min", ""), "break_min": form.get("break_min", ""), "rounds": form.get("rounds", ""),
            "open_ended": bool(form.get("open_ended")),
            "status": form.get("status", "planned"), "new_goals": form.get("new_goals", ""),
            "goals": [{"id": gid, "text": t, "done": gid in done, "removed": gid in remove}
                      for gid, t in zip(form.getlist("goal_id"), form.getlist("goal_text"))]}


@bp.route("/plan/sessions/new", methods=["GET", "POST"])
@login_required
def new():
    if request.method == "GET":
        day = request.args.get("date") or today(g.user).isoformat()
        return _render(d={"title": "", "planned_on": day, "parent": request.args.get("parent", ""), "focus_min": 25,
                          "break_min": 5, "rounds": 4, "open_ended": False, "status": "planned", "goals": [], "new_goals": ""})
    try:
        S.save_form(get_db(), g.user, None, S.SessionEdit(**_from_form(request.form)))
    except (Invalid, NotFound, ValidationError) as e:
        return _render(d=_echo(request.form), error=_error(e), status=400)
    return redirect(safe_next(request.form.get("next")) or url_for("plan.index"))


@bp.route("/plan/sessions/<sid>/edit", methods=["GET", "POST"])
@login_required
def edit(sid):
    db = get_db()
    x = S.get(db, g.user, sid)
    if request.method == "GET":
        return _render(session=x, d=_session_data(x))
    try:
        S.save_form(db, g.user, x["id"], S.SessionEdit(**_from_form(request.form)))
    except (Invalid, NotFound, ValidationError) as e:
        return _render(session=x, d=_echo(request.form), error=_error(e), status=400)
    return redirect(safe_next(request.form.get("next")) or url_for("plan.index"))


@bp.route("/plan/sessions/<sid>/delete", methods=["GET", "POST"])
@login_required
def delete(sid):
    db = get_db()
    s = owned(db, Session, g.user, sid)
    back = safe_next(request.values.get("next")) or url_for("plan.index")
    if request.method == "GET":
        return render_template("session_delete.html", s=s, back=back)
    S.remove(db, g.user, s.id)
    return redirect(back)
