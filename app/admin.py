"""Admin page for invite codes. Only users with is_admin; everyone else gets a 404."""

from datetime import datetime, timezone
from functools import wraps

import uuid

from flask import Blueprint, abort, g, redirect, render_template, request, url_for
from sqlalchemy import select

from app import invites, plans
from app.auth import login_required
from app.db import get_db
from app.models import Invite, User

bp = Blueprint("admin", __name__, url_prefix="/admin")


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapper(*args, **kwargs):
        if not g.user.is_admin:
            abort(404)
        return view(*args, **kwargs)
    return wrapper


@bp.route("/invites", methods=["GET", "POST"])
@admin_required
def invite_list():
    db = get_db()
    new_code = None
    if request.method == "POST":
        try:
            days = min(max(int(request.form.get("days", 14)), 1), 60)
        except ValueError:
            days = 14
        plan = request.form.get("plan", "basic")
        if plan not in plans.PLANS:
            plan = "basic"
        new_code, _ = invites.create(db, request.form.get("note", ""), days, g.user.id, plan)
        db.commit()

    rows = db.execute(
        select(Invite, User.email)
        .outerjoin(User, User.id == Invite.used_by)
        .order_by(Invite.created_at.desc())
        .limit(100)
    ).all()
    now = datetime.now(timezone.utc)
    users = [(u, plans.usage(db, u)) for u in db.scalars(select(User).order_by(User.created_at)).all()]
    return render_template("admin_invites.html", rows=rows, now=now, new_code=new_code, users=users,
                           plans=plans.PLANS.values(), changed=request.args.get("changed") == "1")


@bp.post("/users/<uid>/plan")
@admin_required
def set_plan(uid):
    plan = request.form.get("plan", "")
    try:
        user_id = uuid.UUID(uid)
    except ValueError:
        abort(404)
    if plan not in plans.PLANS:
        abort(400)
    db = get_db()
    user = db.get(User, user_id)
    if user is None:
        abort(404)
    user.plan = plan
    db.commit()
    return redirect(url_for("admin.invite_list", changed=1) + "#users")
