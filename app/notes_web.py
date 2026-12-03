"""Notes on the website: list, search, write, edit, delete. Saving goes through the same rules as Claude's saves
(app/services/records.py): ownership, validation, storage limit."""

import re
import uuid

from flask import Blueprint, Response, abort, g, redirect, render_template, request, url_for
from pydantic import ValidationError
from sqlalchemy import func, or_, select

from app import figures
from app.auth import login_required
from app.db import get_db
from app.paging import paginate
from app.models import NOTE_KIND, NOTE_STATUS, Course, Note, Project
from app.services import records as R
from app.services.common import Invalid, NotFound, iso, owned

bp = Blueprint("notes", __name__)
KIND_LABEL = {"lecture": "Lecture notes", "exercise": "Exercise sheet", "research": "Research note",
              "meeting": "Meeting notes", "other": "Other"}


def _parents(db):
    courses = db.execute(select(Course.id, Course.name, Course.status).where(Course.user_id == g.user.id, Course.archived.is_(False))
                         .order_by((Course.status == "active").desc(), Course.name)).all()
    projects = db.execute(select(Project.id, Project.title).where(Project.user_id == g.user.id)
                          .order_by((Project.status == "active").desc(), Project.title)).all()
    return [(f"c:{i}", n) for i, n, _ in courses], [(f"p:{i}", t) for i, t in projects]


def _parent_value(n) -> str:
    return f"c:{n.course_id}" if n.course_id else f"p:{n.project_id}" if n.project_id else ""


def _split_parent(value: str) -> tuple[str | None, str | None]:
    kind, _, raw = (value or "").partition(":")
    try:
        rid = str(uuid.UUID(raw))
    except ValueError:
        return None, None
    return (rid, None) if kind == "c" else (None, rid) if kind == "p" else (None, None)


def _from_form(f) -> dict:
    course_id, project_id = _split_parent(f.get("parent", ""))
    return {
        "title": f.get("title", "").strip(), "course_id": course_id, "project_id": project_id,
        "kind": f.get("kind") if f.get("kind") in NOTE_KIND else "lecture",
        "number": f.get("number", "").strip() or None, "note_date": f.get("note_date", "").strip() or None,
        "status": f.get("status") if f.get("status") in NOTE_STATUS else "draft",
        "source_url": f.get("source_url", "").strip(), "body": f.get("body", "").replace("\r\n", "\n"),
    }


def _error_text(e: Exception) -> str:
    if isinstance(e, ValidationError):
        names = {"title": "Title", "number": "Number", "note_date": "Date", "source_url": "Source link", "body": "Text"}
        first = e.errors()[0]
        field = names.get(str(first["loc"][0]) if first["loc"] else "", "A field")
        return f"{field}: {first['msg'].removeprefix('Value error, ')}."
    if isinstance(e, NotFound):
        return "That course or project doesn't exist any more. Pick another one."
    return str(e)


def _form(note=None, data=None, error=None, conflict=False, status=200):
    db = get_db()
    courses, projects = _parents(db)
    return render_template("note_edit.html", note=note, d=data, error=error, conflict=conflict, courses=courses,
                           projects=projects, kinds=KIND_LABEL), status


@bp.get("/notes")
@login_required
def index():
    db = get_db()
    q, kind, parent = request.args.get("q", "").strip()[:200], request.args.get("kind", ""), request.args.get("parent", "")
    query = (select(Note.id, Note.title, Note.kind, Note.number, Note.note_date, Note.status, Note.updated_at, Course.name, Project.title,
                    Note.course_id, Note.project_id, Course.color)
             .outerjoin(Course, (Course.id == Note.course_id) & (Course.user_id == g.user.id))
             .outerjoin(Project, (Project.id == Note.project_id) & (Project.user_id == g.user.id))
             .where(Note.user_id == g.user.id))
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(Note.title.ilike(like, escape="\\"), Note.body.ilike(like, escape="\\")))
    if kind in NOTE_KIND:
        query = query.where(Note.kind == kind)
    course_id, project_id = _split_parent(parent)
    if course_id:
        query = query.where(Note.course_id == course_id)
    elif project_id:
        query = query.where(Note.project_id == project_id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    p = paginate(total, 30)
    rows = db.execute(query.order_by(Note.updated_at.desc(), Note.id).limit(p["per"]).offset(p["offset"])).all()
    from app.colors import course_color
    notes = [{"id": str(i), "title": t, "kind": k, "number": n, "date": iso(dt), "status": st, "updated": up,
              "parent": cn or pt or "", "color": course_color(ci or pi, cc if ci else "") if (ci or pi) else ""}
             for i, t, k, n, dt, st, up, cn, pt, ci, pi, cc in rows]
    courses, projects = _parents(db)
    return render_template("notes.html", notes=notes, q=q, kind=kind, parent=parent, kinds=KIND_LABEL,
                           courses=courses, projects=projects, p=p)


@bp.route("/notes/new", methods=["GET", "POST"])
@login_required
def new():
    if request.method == "GET":
        return _form(data={"parent": request.args.get("parent", ""), "kind": request.args.get("kind", "lecture"),
                           "status": "draft", "title": "", "body": "", "number": "", "note_date": "", "source_url": ""})
    data = _from_form(request.form)
    try:
        [saved] = R.save(get_db(), g.user, "note", [R.NoteIn(**data)])
    except (Invalid, NotFound, ValidationError) as e:
        return _form(data={**data, "parent": request.form.get("parent", "")}, error=_error_text(e), status=400)
    return redirect(url_for("views.note", nid=saved["id"]))


@bp.route("/notes/<nid>/edit", methods=["GET", "POST"])
@login_required
def edit(nid):
    db = get_db()
    note = owned(db, Note, g.user, nid)
    current = note.updated_at.isoformat()
    if request.method == "GET":
        return _form(note={"id": str(note.id), "version": current},
                     data={"title": note.title, "parent": _parent_value(note), "kind": note.kind, "number": note.number or "",
                           "note_date": iso(note.note_date) or "", "status": note.status, "source_url": note.source_url,
                           "body": note.body})
    data = _from_form(request.form)
    echo = {**data, "parent": request.form.get("parent", "")}
    if request.form.get("version") != current and request.form.get("force") != "1":
        return _form(note={"id": str(note.id), "version": request.form.get("version", "")}, data=echo, conflict=True, status=409)
    try:
        R.save(db, g.user, "note", [R.NoteIn(id=note.id, **data)])
    except (Invalid, NotFound, ValidationError) as e:
        return _form(note={"id": str(note.id), "version": request.form.get("version", "")}, data=echo,
                     error=_error_text(e), status=400)
    return redirect(url_for("views.note", nid=note.id))


@bp.route("/notes/<nid>/delete", methods=["GET", "POST"])
@login_required
def delete(nid):
    db = get_db()
    note = owned(db, Note, g.user, nid)
    if request.method == "GET":
        return render_template("note_delete.html", note=note)
    back = (url_for("views.course", cid=note.course_id) if note.course_id else
            url_for("views.project", pid=note.project_id) if note.project_id else url_for("notes.index"))
    R.delete(db, g.user, "note", [note.id])
    return redirect(back)


@bp.get("/figures/<key>.svg")
@login_required
def figure(key):
    """A drawn figure. The key is the hash of its source, so the content never changes: browsers may keep it.
    Shown inside <img>, where SVG can't run scripts; opened on its own, the strict policy below still blocks
    everything active (the SVG was also cleaned by the renderer)."""
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        abort(404)
    svg = figures.svg(get_db(), key)
    if svg is None:
        abort(404)
    g.csp_override = "default-src 'none'; sandbox"
    g.cache_control = "private, max-age=31536000, immutable"
    return Response(svg, mimetype="image/svg+xml", headers={"Content-Disposition": "inline"})
