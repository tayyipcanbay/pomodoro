"""Your data: download everything as one JSON file, or delete the account with all its data."""

import json
from datetime import date, datetime, time, timezone
from decimal import Decimal
from uuid import UUID

from flask import Blueprint, Response, g, redirect, render_template, request, session, url_for
from sqlalchemy import delete, select

from app.auth import login_required
from app.db import get_db
from app.models import Base, User

bp = Blueprint("account", __name__)
SKIP = {"oauth_codes", "oauth_grants", "invites"}     # sign-in secrets and invite bookkeeping aren't your content


def _plain(v):
    if isinstance(v, (datetime, date, time)):
        return v.isoformat()
    if isinstance(v, (UUID, Decimal)):
        return str(v) if isinstance(v, UUID) else float(v)
    return v


@bp.get("/settings/export")
@login_required
def export():
    db = get_db()
    u = g.user
    out = {"exported_at": datetime.now(timezone.utc).isoformat(),
           "account": {"email": u.email, "name": u.name, "timezone": u.timezone, "plan": u.plan,
                       "created_at": _plain(u.created_at)}}
    for table in Base.metadata.sorted_tables:
        if table.name in SKIP or "user_id" not in table.c:
            continue
        rows = db.execute(select(table).where(table.c.user_id == u.id)).mappings().all()
        out[table.name] = [{k: _plain(v) for k, v in r.items() if k != "user_id"} for r in rows]
    body = json.dumps(out, ensure_ascii=False, indent=1)
    name = f"pomodoro-{date.today().isoformat()}.json"
    return Response(body, mimetype="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@bp.post("/settings/sign-out-everywhere")
@login_required
def sign_out_everywhere():
    """Every session cookie carries the user's session_epoch; bumping it makes all of them invalid at once
    (a lost laptop, a shared computer). Logging out only ends this browser's session."""
    db = get_db()
    g.user.session_epoch = (g.user.session_epoch or 0) + 1
    db.commit()
    session.clear()
    return redirect(url_for("auth.login", error="signed_out"))


@bp.route("/settings/delete", methods=["GET", "POST"])
@login_required
def delete_account():
    if request.method == "GET":
        return render_template("account_delete.html")
    if request.form.get("email", "").strip().lower() != g.user.email.lower():
        return render_template("account_delete.html", error="Type your email address exactly to confirm."), 400
    db = get_db()
    db.execute(delete(User).where(User.id == g.user.id))      # everything else goes with it (ON DELETE CASCADE)
    db.commit()
    session.clear()
    return redirect(url_for("auth.login", error="deleted"))
