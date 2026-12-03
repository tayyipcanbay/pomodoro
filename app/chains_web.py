"""Chains on the website: start, change and delete targets. The chains themselves show on the Log page."""

from flask import Blueprint, g, redirect, render_template, request, url_for
from pydantic import ValidationError

from app.auth import login_required
from app.db import get_db
from app.models import Target
from app.services import records as R
from app.services.common import Invalid, owned, today

bp = Blueprint("chains", __name__)
KINDS = {"focus_minutes": "Focus time", "active_days": "Study days", "sessions_done": "Finished sessions"}


def _from_form(f) -> dict:
    kind = f.get("kind") if f.get("kind") in KINDS else "focus_minutes"
    try:
        amount = float(f.get("amount", "0").replace(",", "."))
    except ValueError:
        amount = 0
    if kind == "focus_minutes" and f.get("unit") == "hours":
        amount *= 60
    period = "week" if kind == "active_days" else (f.get("period") if f.get("period") in ("day", "week") else "week")
    data = {"kind": kind, "period": period, "amount": int(round(amount))}
    if f.get("starts_on"):
        data["starts_on"] = f["starts_on"]
    return data


def _error(e) -> str:
    if isinstance(e, ValidationError):
        first = e.errors()[0]
        field = {"amount": "How much", "starts_on": "Count from"}.get(str(first["loc"][0]) if first["loc"] else "", "A field")
        return f"{field}: {first['msg'].removeprefix('Value error, ')}."
    return str(e)


def _render(t=None, d=None, error=None, status=200):
    return render_template("chain_edit.html", t=t, d=d, error=error, kinds=KINDS), status


def _data(t: Target) -> dict:
    hours = t.kind == "focus_minutes" and t.amount % 30 == 0 and t.amount >= 120
    return {"kind": t.kind, "period": t.period, "amount": f"{t.amount / 60:g}" if hours else t.amount,
            "unit": "hours" if hours else "minutes", "starts_on": t.starts_on.isoformat()}


@bp.route("/log/chains/new", methods=["GET", "POST"])
@login_required
def new():
    if request.method == "GET":
        return _render(d={"kind": "active_days", "period": "week", "amount": 4, "unit": "hours",
                          "starts_on": today(g.user).isoformat()})
    try:
        R.save(get_db(), g.user, "target", [R.TargetIn(**_from_form(request.form))])
    except (Invalid, ValidationError) as e:
        return _render(d=request.form.to_dict(), error=_error(e), status=400)
    return redirect(url_for("views.log") + "#chains")


@bp.route("/log/chains/<tid>/edit", methods=["GET", "POST"])
@login_required
def edit(tid):
    db = get_db()
    t = owned(db, Target, g.user, tid)
    if request.method == "GET":
        return _render(t=t, d=_data(t))
    try:
        R.save(db, g.user, "target", [R.TargetIn(id=t.id, **_from_form(request.form))])
    except (Invalid, ValidationError) as e:
        return _render(t=t, d=request.form.to_dict(), error=_error(e), status=400)
    return redirect(url_for("views.log") + "#chains")


@bp.route("/log/chains/<tid>/delete", methods=["GET", "POST"])
@login_required
def delete(tid):
    db = get_db()
    t = owned(db, Target, g.user, tid)
    if request.method == "GET":
        from app.services.chains import describe
        return render_template("chain_delete.html", t=t, title=describe(t))
    R.delete(db, g.user, "target", [t.id])
    return redirect(url_for("views.log") + "#chains")
