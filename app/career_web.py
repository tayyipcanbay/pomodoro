"""The Career pages: the profile (sections and entries), the tracks, and the sharing switches.

Sections and tracks are flat rows, so they use the generic forms in app/edit_web.py. Entries have their own
form, because which fields an entry uses depends on its section's RenderCV entry type.

Routes:
  GET       /career                                   overview
  GET       /career/profile                           the profile: sections with their entries
  POST      /career/profile/start                     give an empty profile the usual sections
  GET/POST  /career/profile/header                    name, headline, summary, contact details, links
  GET/POST  /career/profile/sections/<sid>/entries/new
  GET/POST  /career/profile/entries/<eid>             change an entry
  GET/POST  /career/profile/entries/<eid>/delete
  GET       /career/tracks                            the one to three tracks
  GET/POST  /career/sharing                           what the career tools may read of the study data
  GET       /career/applications                      the board: active by status, closed muted and collapsed
  GET       /career/applications/<aid>                 one application: details, events, contacts
"""

from flask import Blueprint, abort, g, redirect, render_template, request, url_for
from pydantic import ValidationError

from app.auth import login_required, safe_next
from app.db import get_db
from app.models import CareerEntry, CareerSection
from app.services import records as R
from app.services.career import applications as CA, overview as CO, profile as CP, sharing as CS, tracks as CT
from app.services.common import Invalid, NotFound, owned

bp = Blueprint("career", __name__, url_prefix="/career")

# The entry fields each form shows, by the section's entry type. Keyed the same as profile.ENTRY_FIELDS, but
# these are form field names rather than the abstract "dates".
FORM_FIELDS: dict[str, tuple[str, ...]] = {
    "education": ("title", "subtitle", "degree", "start_date", "end_date", "date_text", "location", "summary",
                  "highlights"),
    "experience": ("title", "subtitle", "start_date", "end_date", "date_text", "location", "summary", "highlights"),
    "normal": ("title", "start_date", "end_date", "date_text", "location", "summary", "highlights"),
    "publication": ("title", "start_date", "end_date", "date_text", "summary", "authors", "journal", "doi", "url"),
    "one_line": ("title", "subtitle"),
    "bullet": ("title",),
    "text": ("summary",),
}

# What each field is called on screen, per entry type where the word differs.
LABELS: dict[str, dict[str, str]] = {
    "education": {"title": "Institution", "subtitle": "Subject", "degree": "Degree"},
    "experience": {"title": "Organisation", "subtitle": "Your role"},
    "normal": {"title": "Name"},
    "publication": {"title": "Title"},
    "one_line": {"title": "Label", "subtitle": "Details"},
    "bullet": {"title": "Bullet point"},
}
DEFAULT_LABELS = {"title": "Name", "subtitle": "Second line", "degree": "Degree", "start_date": "From",
                  "end_date": "To", "date_text": "Or write the date", "location": "Place", "summary": "Summary",
                  "highlights": "Bullet points", "authors": "Authors", "journal": "Journal", "doi": "DOI",
                  "url": "Link"}
EXTRA_FIELDS = ("authors", "journal", "doi", "url")


def _label(entry_type: str, field: str) -> str:
    return LABELS.get(entry_type, {}).get(field) or DEFAULT_LABELS[field]


# ---------- pages ----------

@bp.get("/")
@login_required
def index():
    db = get_db()
    return render_template("career.html", d=CO.overview(db, g.user))


@bp.get("/profile")
@login_required
def profile():
    db = get_db()
    p = CP.get(db, g.user)
    return render_template("career_profile.html", p=p, sections=CP.sections(db, g.user),
                           counts=CP.counts(db, g.user), labels=CP.LABEL)


@bp.post("/profile/start")
@login_required
def start_profile():
    CP.ensure_starter_sections(get_db(), g.user)
    return redirect(url_for("career.profile"))


@bp.route("/profile/header", methods=["GET", "POST"])
@login_required
def header():
    db = get_db()
    p = CP.get(db, g.user)
    error = None
    if request.method == "POST":
        f = request.form
        data = {k: f.get(k, "").strip() for k in ("full_name", "headline", "email", "phone", "location", "website")}
        data["summary"] = f.get("summary", "").replace("\r\n", "\n")
        try:
            data["socials"] = _parse_socials(f.get("socials", ""))
            R.save_career_profile(db, g.user, R.CareerHeaderIn(**data))
            return redirect(url_for("career.profile", saved=1))
        except (Invalid, ValidationError) as e:
            db.rollback()
            error = _error_text(e)
            return render_template("career_header.html", v=data, error=error,
                                   socials_text=f.get("socials", "")), 400
    return render_template("career_header.html", v=CP.as_dict(p), error=error, socials_text=_socials_text(p.socials))


def _socials_text(socials) -> str:
    return "\n".join(f"{s.get('network', '')} | {s.get('username', '')}" for s in (socials or []) if s.get("network"))


def _parse_socials(text: str) -> list[dict]:
    out = []
    for line in (text or "").splitlines():
        network, sep, username = line.partition("|")
        network, username = network.strip(), username.strip()
        if not network and not username:
            continue
        if not sep or not username:
            raise Invalid("One link per line, as 'GitHub | your-username'.")
        out.append({"network": network[:40], "username": username[:120]})
    if len(out) > 10:
        raise Invalid("At most 10 links.")
    return out


def _error_text(e: Exception) -> str:
    if isinstance(e, ValidationError):
        first = e.errors()[0]
        name = str(first["loc"][0]) if first["loc"] else ""
        msg = first["msg"].removeprefix("Value error, ")
        return f"{DEFAULT_LABELS.get(name, name or 'A field')}: {msg}."
    return str(e)


# ---------- entries ----------

def _entry_form(section, values, entry=None, error=None, status=200):
    fields = [(f, _label(section.entry_type, f)) for f in FORM_FIELDS[section.entry_type]]
    return render_template("career_entry.html", section=section, fields=fields, v=values, entry=entry,
                           error=error, visibilities=("always", "ask", "hidden"),
                           back=safe_next(request.values.get("next")) or url_for("career.profile")), status


def _entry_values(e: CareerEntry) -> dict:
    extra = e.extra or {}
    return {"title": e.title, "subtitle": e.subtitle, "degree": e.degree,
            "start_date": e.start_date.isoformat() if e.start_date else "",
            "end_date": e.end_date.isoformat() if e.end_date else "", "date_text": e.date_text,
            "location": e.location, "summary": e.summary,
            "highlights": "\n".join(e.highlights or []), "evidence": e.evidence, "visibility": e.visibility,
            **{k: _flat(extra.get(k)) for k in EXTRA_FIELDS}}


def _flat(value) -> str:
    """An extra field as one line of text. A list (RenderCV's publication authors) reads as "A, B"."""
    if isinstance(value, list):
        return ", ".join(str(x) for x in value)
    return "" if value is None else str(value)


def _entry_input(section, form) -> dict:
    shown = FORM_FIELDS[section.entry_type]
    data: dict = {"section_id": str(section.id)}
    for name in shown:
        if name in EXTRA_FIELDS:
            continue
        raw = form.get(name, "")
        if name in ("summary",):
            data[name] = raw.replace("\r\n", "\n")
        elif name == "highlights":
            data[name] = [l.strip() for l in raw.replace("\r\n", "\n").split("\n") if l.strip()]
        elif name in ("start_date", "end_date"):
            data[name] = raw.strip() or None
        else:
            data[name] = raw.strip()
    extra = {k: form.get(k, "").strip() for k in EXTRA_FIELDS if k in shown}
    data["extra"] = {k: v for k, v in extra.items() if v}
    data["evidence"] = form.get("evidence", "").replace("\r\n", "\n")
    visibility = form.get("visibility", "always")
    if visibility not in ("always", "ask", "hidden"):
        raise Invalid("Pick one of the visibility options.")
    data["visibility"] = visibility
    return data


@bp.route("/profile/sections/<sid>/entries/new", methods=["GET", "POST"])
@login_required
def new_entry(sid):
    db = get_db()
    section = owned(db, CareerSection, g.user, sid)
    if request.method == "GET":
        return _entry_form(section, {"visibility": "always"})
    try:
        data = _entry_input(section, request.form)
        data["position"] = _next_position(db, section.id)
        R.save(db, g.user, "career_entry", [R.CareerEntryIn(**data)])
    except (Invalid, NotFound, ValidationError) as e:
        db.rollback()
        return _entry_form(section, request.form.to_dict(), error=_error_text(e), status=400)
    return redirect(safe_next(request.form.get("next")) or url_for("career.profile"))


@bp.route("/profile/entries/<eid>", methods=["GET", "POST"])
@login_required
def change_entry(eid):
    db = get_db()
    entry = owned(db, CareerEntry, g.user, eid)
    section = owned(db, CareerSection, g.user, entry.section_id)
    if request.method == "GET":
        return _entry_form(section, _entry_values(entry), entry=entry)
    try:
        R.save(db, g.user, "career_entry", [R.CareerEntryIn(id=entry.id, **_entry_input(section, request.form))])
    except (Invalid, NotFound, ValidationError) as e:
        db.rollback()
        return _entry_form(section, request.form.to_dict(), entry=entry, error=_error_text(e), status=400)
    return redirect(safe_next(request.form.get("next")) or url_for("career.profile"))


@bp.route("/profile/entries/<eid>/delete", methods=["GET", "POST"])
@login_required
def delete_entry(eid):
    db = get_db()
    entry = owned(db, CareerEntry, g.user, eid)
    back = safe_next(request.values.get("next")) or url_for("career.profile")
    if request.method == "GET":
        return render_template("career_entry_delete.html", entry=entry, back=back)
    R.delete(db, g.user, "career_entry", [entry.id])
    return redirect(back)


def _next_position(db, section_id) -> int:
    from sqlalchemy import func, select
    last = db.scalar(select(func.max(CareerEntry.position))
                     .where(CareerEntry.user_id == g.user.id, CareerEntry.section_id == section_id))
    return 0 if last is None else last + 1


# ---------- tracks ----------

@bp.get("/tracks")
@login_required
def tracks():
    db = get_db()
    rows = CT.listing(db, g.user)
    return render_template("career_tracks.html", tracks=rows, missing=CT.missing_preferences(db, g.user),
                           active=sum(1 for t in rows if not t["archived"]), limit=R.MAX_TRACKS)


# ---------- sharing ----------

@bp.route("/sharing", methods=["GET", "POST"])
@login_required
def sharing():
    db = get_db()
    error = None
    if request.method == "POST":
        wanted = set(request.form.getlist("share"))
        unknown = wanted - set(CS.CATEGORIES)
        if unknown:
            abort(400)
        data = {column: (name in wanted) for name, (column, _) in CS.CATEGORIES.items()}
        try:
            R.save_career_profile(db, g.user, R.CareerProfileIn(**data))
            return redirect(url_for("career.sharing", saved=1))
        except (Invalid, ValidationError) as e:
            db.rollback()
            error = _error_text(e)
    return render_template("career_sharing.html", categories=CS.state(db, g.user), error=error,
                           saved=request.args.get("saved") == "1")


# ---------- applications ----------

@bp.get("/applications")
@login_required
def applications():
    db = get_db()
    return render_template("career_applications.html", b=CA.board(db, g.user))


@bp.get("/applications/<aid>")
@login_required
def application(aid):
    db = get_db()
    CA.mark_opened(db, g.user, aid)
    d = CA.detail(db, g.user, aid)
    keys = (("events", "History"), ("contacts", "Contacts"))
    tab = request.args.get("tab") if request.args.get("tab") in dict(keys) else "events"
    counts = {"events": len(d["events"]), "contacts": len(d["contacts"])}
    tabs = [(k, text, counts[k], url_for("career.application", aid=aid, tab=None if k == "events" else k))
            for k, text in keys]
    return render_template("career_application.html", d=d, tab=tab, tabs=tabs)
