"""JSON API used by the timer page. Same login cookie as the site; every change needs the CSRF header."""

from functools import wraps
from zoneinfo import available_timezones

from flask import Blueprint, current_app, g, jsonify, request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from app.db import get_db
from app.models import Course, Project
from app.services import sessions as S
from app.services.common import Invalid, NotFound
from datetime import date

bp = Blueprint("api", __name__, url_prefix="/api")
TIMEZONES = frozenset(available_timezones())


def api_login(view):
    @wraps(view)
    def wrapper(*a, **kw):
        if g.user is None:
            return jsonify(error="login required"), 401
        return view(*a, **kw)
    return wrapper


def body(model):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise Invalid("Send a JSON object.")
    return model.model_validate(data)


@bp.errorhandler(NotFound)
def _nf(e):
    return jsonify(error="not found"), 404


@bp.errorhandler(Invalid)
def _inv(e):
    return jsonify(error=str(e)), 400


@bp.errorhandler(ValidationError)
def _val(e):
    msgs = [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()[:5]]
    return jsonify(error="invalid input", details=msgs), 422


# ---------- sessions ----------

@bp.get("/today")
@api_login
def today():
    day = request.args.get("date")
    try:
        day = date.fromisoformat(day) if day else None
    except ValueError:
        raise Invalid("date must be YYYY-MM-DD") from None
    return {**S.list_for_day(get_db(), g.user, day), "timezone": g.user.timezone}


@bp.post("/sessions")
@api_login
def create_session():
    return S.create(get_db(), g.user, body(S.SessionIn)), 201


@bp.get("/sessions/<sid>")
@api_login
def get_session(sid):
    return S.get(get_db(), g.user, sid)


@bp.patch("/sessions/<sid>")
@api_login
def patch_session(sid):
    return S.update(get_db(), g.user, sid, body(S.SessionPatch))


@bp.post("/sessions/<sid>/finish")
@api_login
def finish_session(sid):
    return S.finish(get_db(), g.user, sid)


@bp.post("/sessions/reorder")
@api_login
def reorder_sessions():
    data = body(S.Reorder)
    return S.reorder(get_db(), g.user, data.planned_on, data.ids)


@bp.get("/day-focus")
@api_login
def day_focus():
    try:
        day = date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        return jsonify({"error": "bad date"}), 400
    return S.day_focus(get_db(), g.user, day)


@bp.delete("/sessions/<sid>")
@api_login
def delete_session(sid):
    S.remove(get_db(), g.user, sid)
    return {"ok": True}


@bp.post("/sessions/<sid>/goals")
@api_login
def add_goal(sid):
    return S.add_goal(get_db(), g.user, sid, body(S.GoalIn)), 201


@bp.patch("/goals/<gid>")
@api_login
def patch_goal(gid):
    return S.update_goal(get_db(), g.user, gid, body(S.GoalPatch))


@bp.delete("/goals/<gid>")
@api_login
def delete_goal(gid):
    return S.remove_goal(get_db(), g.user, gid)


@bp.post("/sessions/<sid>/intervals")
@api_login
def add_interval(sid):
    return S.record_interval(get_db(), g.user, sid, body(S.IntervalIn)), 201


# ---------- small helpers for the page ----------

@bp.get("/options")
@api_login
def options():
    """Courses and projects to pick from when adding a session by hand."""
    db = get_db()
    courses = db.execute(select(Course.id, Course.name).where(
        Course.user_id == g.user.id, Course.status.in_(("active", "exam_registered", "planned")),
        Course.archived.is_(False)).order_by(Course.name)).all()
    projects = db.execute(select(Project.id, Project.title).where(
        Project.user_id == g.user.id, Project.status.in_(("active", "idea", "paused"))).order_by(Project.title)).all()
    return {"courses": [{"id": str(i), "name": n} for i, n in courses],
            "projects": [{"id": str(i), "name": n} for i, n in projects]}


class MePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timezone: str = Field(max_length=64)


@bp.patch("/me")
@api_login
def patch_me():
    data = body(MePatch)
    if data.timezone not in TIMEZONES:
        raise Invalid("Unknown timezone.")
    g.user.timezone = data.timezone
    get_db().commit()
    return {"timezone": g.user.timezone}


# ---------- notes ----------

class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(max_length=200_000)


@bp.post("/notes/preview")
@api_login
def note_preview():
    """Render Markdown the same way the note page will (maths, code, solutions, figures). New figures are drawn
    now (they count toward the daily figure limit); problems come back so the editor can show them."""
    from app import figures
    from app.render import markdown
    text = body(PreviewIn).body
    try:
        result = figures.ensure(get_db(), g.user, text)
    except Exception:
        get_db().rollback()
        current_app.logger.exception("drawing figures for a preview failed")
        result = {"problems": ["The figures couldn't be drawn right now. Try the preview again."]}
    return jsonify(html=str(markdown(text)), figures=result)
