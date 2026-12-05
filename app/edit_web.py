"""Edit everything Claude can edit, on the website.

One form per kind of record, described as data (FORMS below). Saving goes through app/services/records.py,
the same code Claude's save_* tools use: same validation, same ownership checks, same storage limit.
Notes, sessions and chains have their own richer pages (notes_web, plan_web, chains_web).

Routes:
  GET/POST /edit/<kind>/new                 add (fields can be prefilled from the query string)
  GET/POST /edit/<kind>/<id>                change
  GET/POST /edit/<kind>/<id>/delete         delete, after a confirmation page
  POST     /edit/<kind>/<id>/set            one-click changes: a status, a rating, reviewed, move up/down
  POST     /edit/topic/<id>/practice        record how well a topic sits now (spaced review)
Quick changes answer JSON when the page sent them with fetch (header X-Requested-With: fetch), else redirect back.
"""

import uuid
from dataclasses import dataclass, field

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for
from pydantic import ValidationError
from sqlalchemy import select

from app import colors
from app.auth import login_required, safe_next
from app.db import get_db
from app.models import (
    APPLICATION_CONTACT_ROLE, APPLICATION_STATUS, APPLICATION_TYPE, CAREER_ENTRY_TYPE, COURSE_MODE, COURSE_STATUS,
    DEADLINE_STATUS, DEADLINE_TYPE, EXAM_TYPE, EXPERIMENT_STATUS, LEVEL, LOG_STATUS, LOG_TYPE, MILESTONE_STATUS,
    PAPER_STATUS, PROJECT_KIND, PROJECT_STATUS, REMOTE_PREF, SALARY_PERIOD,
    Application, CareerSection, CareerTrack, Course, Milestone, Project, Requirement, Term, Topic, User,
)
from app.services import records as R
from app.services.common import Invalid, NotFound, owned

bp = Blueprint("edit", __name__, url_prefix="/edit")


# ---------- form descriptions ----------

@dataclass
class F:
    name: str
    label: str
    kind: str = "text"        # text area md date time int dec select bool ref parent tags links langs color
    choices: tuple = ()       # select: allowed values
    ref: str = ""             # ref: course | project | term | requirement
    span: int = 6             # width on a 6-column grid: 2 = a third, 3 = a half, 6 = the whole row
    blank: str = ""           # select/ref: text of the empty option (empty = no empty option)
    help: str = ""
    max: int = 300
    placeholder: str = ""
    lo: float | None = None
    hi: float | None = None
    step: str = "1"


@dataclass
class Form:
    noun: str                 # "course"
    fields: list[F]
    title_field: str = "title"
    intro: str = ""
    labels: dict = field(default_factory=dict)   # nicer labels for choice values


STATUS_WORDS = {"exam_registered": "Registered for the exam", "to_read": "To read", "in_progress": "In progress",
                "self_study": "Self-study", "team_project": "Team project", "exam_registration": "Exam registration",
                "mock_exam": "Mock exam", "project_work": "Project work", "long_break": "Long break"}

FORMS: dict[str, Form] = {
    "course": Form("course", [
        F("name", "Name", span=4, max=200, placeholder="e.g. Numerical ODEs"),
        F("code", "Code", span=2, max=60, placeholder="optional"),
        F("status", "Status", "select", COURSE_STATUS, span=2),
        F("credits", "Credits", "dec", span=2, lo=0, hi=999, step="0.5"),
        F("term_id", "Term", "ref", ref="term", span=2, blank="No term"),
        F("requirement_id", "Counts toward", "ref", ref="requirement", span=3, blank="Not in a block"),
        F("mode", "How you take it", "select", COURSE_MODE, span=3, blank="Not set"),
        F("exam_type", "Exam", "select", EXAM_TYPE, span=2, blank="Not set"),
        F("exam_date", "Exam date", "date", span=2),
        F("attempt", "Attempt", "int", span=2, lo=1, hi=10),
        F("grade", "Grade", "dec", span=2, lo=0, hi=9999, step="0.1", help="Once it's graded"),
        F("risk", "Risk", "select", LEVEL, span=2, blank="Not set"),
        F("counts_for_gpa", "Counts toward the GPA", "bool", span=2),
        F("lecturer", "Lecturer", span=3, max=200),
        F("materials_url", "Materials link", span=3, max=2000, placeholder="https://…"),
        F("color", "Colour", "color"),
        F("notes", "About this course", "md", max=50_000, help="Markdown. Rules, what the exam looks like, anything worth remembering."),
        F("archived", "Archived (hidden from lists and pickers)", "bool"),
    ], title_field="name"),
    "topic": Form("topic", [
        F("course_id", "Course", "ref", ref="course", span=3),
        F("name", "Topic", span=3, placeholder="e.g. Runge–Kutta stability"),
        F("mastery", "How well you know it", "select", ("0", "1", "2", "3"), span=2),
        F("exam_weight", "Exam weight", "select", LEVEL, span=2, blank="Not set"),
        F("week", "Week", "int", span=2, lo=0, hi=100),
        F("next_review", "Next review", "date", span=3, help="Set by itself when you record practice"),
        F("last_reviewed", "Last reviewed", "date", span=3),
        F("weak_points", "Weak points", "area", max=50_000, placeholder="- where you got stuck"),
        F("source", "Where it is in the material", max=2000, placeholder="e.g. Script ch. 3, p. 41–48"),
    ], title_field="name", labels={"0": "0 · not seen yet", "1": "1 · seen it", "2": "2 · can explain it", "3": "3 · exam-ready"}),
    "requirement": Form("curriculum block", [
        F("name", "Name", span=4, max=120, placeholder="e.g. Mathematics electives"),
        F("required_credits", "Credits needed", "dec", span=2, lo=0, hi=9999, step="0.5"),
        F("notes", "Notes", "area", max=50_000),
    ], title_field="name", intro="A part of your degree that needs a number of credits, like a specialisation or the electives."),
    "term": Form("term", [
        F("name", "Name", span=2, max=60, placeholder="e.g. WiSe 26/27"),
        F("starts_on", "Starts", "date", span=2),
        F("ends_on", "Ends", "date", span=2),
        F("lectures_start", "Lectures start", "date", span=3),
        F("lectures_end", "Lectures end", "date", span=3),
        F("break_start", "Break starts", "date", span=3),
        F("break_end", "Break ends", "date", span=3),
        F("notes", "Notes", "area", max=50_000),
    ], title_field="name"),
    "project": Form("project", [
        F("title", "Title"),
        F("kind", "Kind", "select", PROJECT_KIND, span=2),
        F("status", "Status", "select", PROJECT_STATUS, span=2),
        F("course_id", "Counts as", "ref", ref="course", span=2, blank="No course"),
        F("supervisor", "Supervisor", span=3, max=200),
        F("collaborators", "Collaborators", span=3, max=2000),
        F("starts_on", "Started", "date", span=3),
        F("target_on", "Due", "date", span=3),
        F("question", "Research question", "md", max=50_000),
        F("links", "Links", "links", help="One per line: a label, a | and the link. Example: Overleaf | https://…"),
    ]),
    "milestone": Form("milestone", [
        F("project_id", "Project", "ref", ref="project", span=3),
        F("title", "Milestone", span=3),
        F("status", "Status", "select", MILESTONE_STATUS, span=2),
        F("target_on", "Target date", "date", span=2),
        F("done_on", "Done on", "date", span=2, help="Filled in when you mark it done"),
        F("description", "Description", "area", max=50_000),
    ]),
    "paper": Form("paper", [
        F("title", "Title", max=2000),
        F("authors", "Authors", span=4, max=5000),
        F("year", "Year", "int", span=2, lo=1000, hi=2200),
        F("venue", "Venue", span=2, max=300),
        F("status", "Reading status", "select", PAPER_STATUS, span=2),
        F("rating", "Rating", "select", ("1", "2", "3", "4", "5"), span=2, blank="Not rated"),
        F("url", "Link", span=4, max=2000, placeholder="https://…"),
        F("doi", "DOI", span=2, max=200),
        F("tags", "Tags", "tags", help="Separated by commas"),
        F("summary", "Summary", "area", max=50_000),
        F("notes", "Your notes", "area", max=50_000),
    ], labels={"1": "★", "2": "★★", "3": "★★★", "4": "★★★★", "5": "★★★★★"}),
    "experiment": Form("experiment", [
        F("project_id", "Project", "ref", ref="project", span=3),
        F("title", "Experiment", span=3),
        F("status", "Status", "select", EXPERIMENT_STATUS, span=2),
        F("started_on", "Started", "date", span=2),
        F("finished_on", "Finished", "date", span=2),
        F("hypothesis", "Hypothesis", "area", max=50_000),
        F("setup", "Setup", "area", max=50_000),
        F("result", "Result", "area", max=50_000),
        F("results_url", "Results link", max=2000, placeholder="https://…"),
    ]),
    "deadline": Form("deadline", [
        F("title", "What", span=4),
        F("type", "Type", "select", DEADLINE_TYPE, span=2),
        F("due_on", "Date", "date", span=2),
        F("due_time", "Time", "time", span=2),
        F("parent", "For", "parent", span=2, blank="Nothing specific"),
        F("status", "Status", "select", DEADLINE_STATUS, span=3),
        F("confirmed", "Date confirmed (from an official source)", "bool", span=3),
        F("notes", "Notes", "area", max=50_000),
    ]),
    "log_entry": Form("log entry", [
        F("title", "What you did", span=4),
        F("occurred_on", "Day", "date", span=2),
        F("type", "Type", "select", LOG_TYPE, span=2),
        F("parent", "For", "parent", span=2, blank="Nothing specific"),
        F("minutes", "Minutes", "int", span=2, lo=0, hi=100_000),
        F("score_pct", "Score %", "dec", span=2, lo=0, hi=100, step="0.5", help="Mock exams"),
        F("status", "Status", "select", LOG_STATUS, span=2, blank="Not set"),
        F("reviewed", "Gone through with Claude", "bool", span=2),
        F("takeaways", "Takeaways", "area", max=50_000, placeholder="What clicked, what didn't"),
        F("next_actions", "Next steps", "area", max=50_000),
        F("body", "Details", "md", max=200_000),
    ]),
    "career_section": Form("section", [
        F("name", "Name", span=4, max=120, placeholder="e.g. Projects"),
        F("entry_type", "What goes in it", "select", CAREER_ENTRY_TYPE, span=2),
        F("hidden", "Hidden (kept in your profile, never on a CV)", "bool"),
    ], title_field="name", intro="A section of your CV. Its type decides which fields its entries have.",
        labels={"education": "Degrees and schools", "experience": "Jobs and roles",
                "normal": "Dated entries (projects, awards, certificates)", "publication": "Publications",
                "one_line": "One line each (skills, languages)", "bullet": "Bullet points", "text": "Free text"}),
    "career_track": Form("career track", [
        F("name", "Name", span=4, max=120, placeholder="e.g. Quantum software"),
        F("seniority", "Level", span=2, max=120, placeholder="e.g. working student"),
        F("roles", "Roles you're after", "area", max=50_000, placeholder="Job titles or programmes, one per line"),
        F("fields", "Fields", "area", max=50_000),
        F("locations", "Places", "tags", span=3, help="Separated by commas"),
        F("remote", "On site or remote", "select", REMOTE_PREF, span=3, blank="Not set"),
        F("earliest_start", "Could start", "date", span=3),
        F("latest_start", "Must start by", "date", span=3),
        F("salary_min", "Pay from", "dec", span=2, lo=0, hi=99_999_999, step="100"),
        F("salary_max", "Pay to", "dec", span=2, lo=0, hi=99_999_999, step="100"),
        F("salary_currency", "Currency", span=1, max=3, placeholder="EUR"),
        F("salary_period", "Per", "select", SALARY_PERIOD, span=1, blank="Not set"),
        F("languages", "Languages", "langs", help="One per line: the language, a | and your level. Example: German | B2"),
        F("company_types", "Kinds of employer", "tags", help="Separated by commas, e.g. startup, research institute"),
        F("work_permit", "Work permit", "area", max=50_000,
          help="Your own situation, in your own words. Claude never guesses this."),
        F("notes", "Anything else", "area", max=50_000),
        F("archived", "Archived (doesn't count toward the limit of three)", "bool"),
    ], title_field="name",
        intro="One direction you're applying in. Up to three at a time, each with its own preferences."),
    "application": Form("application", [
        F("organisation", "Organisation", span=3, max=300),
        F("position", "Position", span=3, max=300, placeholder="Job title or programme name"),
        F("type", "Type", "select", APPLICATION_TYPE, span=2),
        F("status", "Status", "select", APPLICATION_STATUS, span=2),
        F("track_id", "Track", "ref", ref="career_track", span=2, blank="No track"),
        F("location", "Location", span=3, max=200),
        F("remote", "On site or remote", "select", REMOTE_PREF, span=3, blank="Not set"),
        F("deadline", "Deadline", "date", span=2),
        F("applied_on", "Applied on", "date", span=2),
        F("closed_on", "Closed on", "date", span=2),
        F("url", "Posting link", span=3, max=2000, placeholder="https://…"),
        F("apply_url", "Apply link", span=3, max=2000, placeholder="If different from the posting"),
        F("outcome", "What actually happened", "area", max=50_000),
        F("notes", "Notes", "area", max=50_000),
    ], title_field="organisation", intro=(
        "Fields specific to the type (a PhD's supervisor, a job's salary range …) aren't here: Claude sets "
        "them, or see the raw object below."),
        labels={"job": "Job", "internship": "Internship", "working_student": "Working student", "phd": "PhD",
                "master": "Master's", "bachelor": "Bachelor's", "scholarship": "Scholarship",
                "fellowship": "Fellowship", "other": "Other"}),
    "application_contact": Form("contact", [
        F("application_id", "Application", "ref", ref="application", span=4),
        F("name", "Name", span=2, max=200),
        F("role", "Role", "select", APPLICATION_CONTACT_ROLE, span=2),
        F("email", "Email", span=3, max=320),
        F("phone", "Phone", span=3, max=40),
        F("link", "Link", max=2000, placeholder="https://…"),
        F("notes", "Notes", "area", max=50_000),
    ], title_field="name"),
}

KIND_MODEL = {k: R.KINDS[k].model for k in FORMS}

# One-click changes: which fields, which values.
QUICK = {
    "milestone": {"status": MILESTONE_STATUS},
    "paper": {"status": PAPER_STATUS, "rating": ("1", "2", "3", "4", "5", "")},
    "deadline": {"status": DEADLINE_STATUS},
    "experiment": {"status": EXPERIMENT_STATUS},
    "course": {"status": COURSE_STATUS},
    "project": {"status": PROJECT_STATUS},
    "log_entry": {"reviewed": ("true", "false")},
}
MOVABLE = {"milestone": (Milestone, "project_id"), "requirement": (Requirement, None), "topic": (Topic, "course_id"),
           "career_section": (CareerSection, None)}

DELETE_WARNING = {
    "course": "Its topics and notes are deleted too. Sessions, log entries and deadlines stay, without the course.",
    "project": "Its milestones, experiments and notes are deleted too. Papers stay in your library.",
    "requirement": "Its courses stay, just not in a block any more.",
    "term": "Its courses stay, just without a term.",
    "topic": "Notes and log entries stay, without this topic.",
    "experiment": "Log entries about it stay.",
    "paper": "It's removed from every project too.",
    "log_entry": "",
    "milestone": "",
    "deadline": "",
    "career_section": "Its entries are deleted too.",
    "career_track": "Your applications stay, just not in a track any more.",
    "application": "Its status history and contacts are deleted too.",
    "application_contact": "",
}


# ---------- helpers ----------

def _form_or_404(kind: str) -> Form:
    if kind not in FORMS:
        abort(404)
    return FORMS[kind]


def _choices(db, ref: str) -> list[tuple[str, str]]:
    uid = g.user.id
    if ref == "course":
        rows = db.execute(select(Course.id, Course.name, Course.archived).where(Course.user_id == uid)
                          .order_by(Course.archived, (Course.status == "active").desc(), Course.name)).all()
        return [(str(i), n + (" (archived)" if a else "")) for i, n, a in rows]
    if ref == "project":
        rows = db.execute(select(Project.id, Project.title).where(Project.user_id == uid)
                          .order_by((Project.status == "active").desc(), Project.title)).all()
        return [(str(i), t) for i, t in rows]
    if ref == "term":
        rows = db.execute(select(Term.id, Term.name).where(Term.user_id == uid).order_by(Term.starts_on.desc().nulls_last(), Term.name)).all()
        return [(str(i), n) for i, n in rows]
    if ref == "requirement":
        rows = db.execute(select(Requirement.id, Requirement.name).where(Requirement.user_id == uid)
                          .order_by(Requirement.position, Requirement.name)).all()
        return [(str(i), n) for i, n in rows]
    if ref == "career_track":
        rows = db.execute(select(CareerTrack.id, CareerTrack.name).where(CareerTrack.user_id == uid,
                                                                          CareerTrack.archived.is_(False))
                          .order_by(CareerTrack.position, CareerTrack.name)).all()
        return [(str(i), n) for i, n in rows]
    if ref == "application":
        rows = db.execute(select(Application.id, Application.organisation, Application.position)
                          .where(Application.user_id == uid).order_by(Application.created_at.desc())).all()
        return [(str(i), f"{org} — {pos}") for i, org, pos in rows]
    return []


def _parent_choices(db) -> tuple[list, list]:
    from app.notes_web import _parents
    return _parents(db)


def _id_or_none(raw: str):
    try:
        return str(uuid.UUID(raw)) if raw else None
    except ValueError:
        raise Invalid("Pick one of the options in the list.") from None


def _langs_text(languages) -> str:
    out = []
    for x in languages or []:
        if isinstance(x, dict) and x.get("language"):
            out.append(f"{x['language']} | {x['level']}" if x.get("level") else x["language"])
    return "\n".join(out)


def _parse_langs(text: str) -> list[dict]:
    langs = []
    for line in (text or "").splitlines():
        language, _, level = line.partition("|")
        language, level = language.strip(), level.strip()
        if not language:
            continue
        langs.append({"language": language[:60], "level": level[:40]})
    if len(langs) > 20:
        raise Invalid("At most 20 languages.")
    return langs


def _links_text(links) -> str:
    out = []
    for l in links or []:
        if isinstance(l, dict) and l.get("url"):
            out.append(f"{l['label']} | {l['url']}" if l.get("label") else l["url"])
    return "\n".join(out)


def _parse_links(text: str) -> list[dict]:
    links = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        label, sep, url = line.rpartition("|")
        if not sep:
            label, url = "", line
        links.append({"label": label.strip()[:200], "url": url.strip()})
    if len(links) > 30:
        raise Invalid("At most 30 links.")
    return links


def form_values(spec: Form, row) -> dict:
    """A record as the strings the form shows."""
    out = {}
    for f in spec.fields:
        if f.kind == "parent":
            out[f.name] = f"c:{row.course_id}" if row.course_id else f"p:{row.project_id}" if row.project_id else ""
            continue
        v = getattr(row, f.name)
        if f.kind == "bool":
            out[f.name] = bool(v)
        elif f.kind == "tags":
            out[f.name] = ", ".join(v or [])
        elif f.kind == "links":
            out[f.name] = _links_text(v)
        elif f.kind == "langs":
            out[f.name] = _langs_text(v)
        elif f.kind == "time":
            out[f.name] = v.strftime("%H:%M") if v else ""
        elif f.kind == "dec":
            out[f.name] = "" if v is None else (f"{float(v):g}")
        elif v is None:
            out[f.name] = ""
        else:
            out[f.name] = str(v)
    return out


def _defaults(kind: str) -> dict:
    """Starting values for a new record, from the column defaults."""
    spec = FORMS[kind]
    model = KIND_MODEL[kind]
    out = {}
    for f in spec.fields:
        if f.kind == "parent":
            out[f.name] = ""
            continue
        col = model.__table__.c[f.name]
        d = col.default.arg if col.default is not None and not callable(col.default.arg) else None
        if f.kind == "bool":
            out[f.name] = bool(d)
        elif f.kind == "select" and d is not None:
            out[f.name] = str(d)
        else:
            out[f.name] = ""
    if kind == "course":
        out["counts_for_gpa"] = True
    return out


def to_input(spec: Form, form, creating: bool, kind: str | None = None) -> dict:
    """Form strings → the dict records.save expects. When changing a record, every field on the form is sent,
    so emptying a field clears it (except fields that can't be empty, like a course's attempt: those keep their value)."""
    kind = kind or next(k for k, v in FORMS.items() if v is spec)
    table = KIND_MODEL[kind].__table__
    data: dict = {}
    for f in spec.fields:
        raw = form.get(f.name, "")
        raw = raw.strip() if isinstance(raw, str) and f.kind not in ("area", "md") else raw
        if f.kind == "bool":
            v = form.get(f.name) in ("1", "on", "true")
        elif f.kind in ("area", "md"):
            v = (raw or "").replace("\r\n", "\n")
        elif f.kind in ("date", "time", "int"):
            v = raw or None
        elif f.kind == "dec":
            v = raw.replace(",", ".") if raw else None
        elif f.kind == "select":
            if raw == "" and f.blank:
                v = None
            elif raw in f.choices:
                v = int(raw) if f.name in ("mastery", "rating") else raw
            else:
                raise Invalid(f"{f.label}: pick one of the options.")
        elif f.kind == "ref":
            v = _id_or_none(raw)
        elif f.kind == "parent":
            which, _, rid = raw.partition(":")
            rid = _id_or_none(rid) if raw else None
            data["course_id"] = rid if which == "c" else None
            data["project_id"] = rid if which == "p" else None
            if raw and which not in ("c", "p"):
                raise Invalid(f"{f.label}: pick one of the options.")
            continue
        elif f.kind == "tags":
            v = [t.strip() for t in raw.split(",") if t.strip()]
        elif f.kind == "links":
            v = _parse_links(raw)
        elif f.kind == "langs":
            v = _parse_langs(raw)
        elif f.kind == "color":
            v = raw                      # records.py checks it looks like #3b5b9a
        else:
            v = raw
        if creating and v in (None, "", []) and f.kind not in ("bool",):
            continue                     # keep the column default
        if not creating and v is None and f.name in table.c and not table.c[f.name].nullable:
            continue                     # can't be emptied: keep what's there
        data[f.name] = v
    if creating:
        labels = {f.name: f.label for f in spec.fields}
        for name in R.KINDS[kind].required:
            if data.get(name) in (None, "") and name in labels:
                raise Invalid(f"{labels[name]}: can't be empty.")
    return data


def _nice_error(spec: Form, e: Exception) -> str:
    if isinstance(e, ValidationError):
        labels = {f.name: f.label for f in spec.fields}
        labels.update(course_id="Course", project_id="Project")
        first = e.errors()[0]
        name = str(first["loc"][0]) if first["loc"] else ""
        msg = first["msg"].removeprefix("Value error, ")
        if first["type"] == "string_too_short":
            msg = "can't be empty"
        return f"{labels.get(name, 'A field')}: {msg}."
    if isinstance(e, NotFound):
        return "Something this form points to doesn't exist any more. Reload and try again."
    return str(e)


def _default_back(kind: str, row=None, data: dict | None = None) -> str:
    data = data or {}
    def pick(k):
        return (getattr(row, k, None) if row is not None else None) or data.get(k)
    if kind == "course" and row is not None:
        return url_for("views.course", cid=row.id)
    if kind == "topic" and pick("course_id"):
        return url_for("views.course", cid=pick("course_id"))
    if kind == "project" and row is not None:
        return url_for("views.project", pid=row.id)
    if kind in ("milestone", "experiment") and pick("project_id"):
        return url_for("views.project", pid=pick("project_id"), tab=None if kind == "milestone" else "experiments")
    if kind == "paper":
        return url_for("views.papers")
    if kind == "log_entry":
        return url_for("views.log")
    if kind in ("requirement", "term"):
        return url_for("views.study")
    if kind == "career_section":
        return url_for("career.profile")
    if kind == "career_track":
        return url_for("career.tracks")
    if kind == "application" and row is not None:
        return url_for("career.application", aid=row.id)
    if kind == "application_contact" and pick("application_id"):
        return url_for("career.application", aid=pick("application_id"))
    if kind == "deadline":
        if pick("course_id"):
            return url_for("views.course", cid=pick("course_id"))
        if pick("project_id"):
            return url_for("views.project", pid=pick("project_id"))
        return url_for("views.home")
    return url_for("views.home")


def _back(kind, row=None, data=None) -> str:
    return safe_next(request.values.get("next")) or _default_back(kind, row, data)


def _render(kind: str, values: dict, row=None, error: str | None = None, status: int = 200, extra: dict | None = None):
    spec = FORMS[kind]
    db = get_db()
    refs = {f.ref: _choices(db, f.ref) for f in spec.fields if f.kind == "ref"}
    parents = _parent_choices(db) if any(f.kind == "parent" for f in spec.fields) else ([], [])
    title_value = getattr(row, spec.title_field, "") if row is not None else ""
    return render_template("edit_form.html", kind=kind, spec=spec, v=values, row=row, error=error, refs=refs,
                           parents=parents, back=_back(kind, row, values), title_value=title_value,
                           palette=colors.PALETTE, auto_color=colors.course_color(row.id, "") if kind == "course" and row else None,
                           words=STATUS_WORDS, extra=extra or {}), status


# ---------- pages ----------

@bp.route("/<kind>/new", methods=["GET", "POST"])
@login_required
def new(kind):
    spec = _form_or_404(kind)
    extra = {}
    if kind == "paper":
        pid = request.values.get("link_project_id", "")
        if pid:
            try:
                p = owned(get_db(), Project, g.user, pid)
                extra = {"link_project_id": str(p.id), "link_project": p.title, "why_relevant": request.values.get("why_relevant", "")}
            except NotFound:
                extra = {}
    if request.method == "GET":
        values = _defaults(kind)
        for f in spec.fields:                                  # prefill from the link, e.g. ?project_id=…
            if f.name in request.args:
                values[f.name] = request.args[f.name] if f.kind != "bool" else request.args[f.name] in ("1", "true")
        return _render(kind, values, extra=extra)
    try:
        data = to_input(spec, request.form, creating=True, kind=kind)
        if kind in MOVABLE and "position" not in data:          # new milestones, blocks and topics go last
            data["position"] = _next_position(get_db(), kind, data)
        if extra.get("link_project_id"):
            data["link_project_id"] = extra["link_project_id"]
            if request.form.get("why_relevant", "").strip():
                data["why_relevant"] = request.form["why_relevant"].strip()[:2000]
        [saved] = R.save(get_db(), g.user, kind, [R.KINDS[kind].schema(**data)])
    except (Invalid, NotFound, ValidationError) as e:
        echo = {f.name: request.form.get(f.name, "") if f.kind != "bool" else request.form.get(f.name) in ("1", "on")
                for f in spec.fields}
        return _render(kind, echo, error=_nice_error(spec, e), status=400, extra=extra)
    row = owned(get_db(), KIND_MODEL[kind], g.user, saved["id"])
    if request.form.get("again") and not extra:
        # "Add and add another": the same empty form again, still linked to the same course or project.
        keep = {f.name: request.form[f.name] for f in spec.fields
                if f.kind in ("ref", "parent") and request.form.get(f.name)}
        name = str(getattr(row, spec.title_field, "") or "")[:80]
        return redirect(url_for("edit.new", kind=kind, next=safe_next(request.form.get("next")), added=name, **keep))
    return redirect(_back(kind, row, data))


@bp.route("/<kind>/<rid>", methods=["GET", "POST"])
@login_required
def change(kind, rid):
    spec = _form_or_404(kind)
    db = get_db()
    row = owned(db, KIND_MODEL[kind], g.user, rid)
    if request.method == "GET":
        return _render(kind, form_values(spec, row), row=row)
    try:
        data = to_input(spec, request.form, creating=False, kind=kind)
        R.save(db, g.user, kind, [R.KINDS[kind].schema(id=row.id, **data)])
    except (Invalid, NotFound, ValidationError) as e:
        db.rollback()
        echo = {f.name: request.form.get(f.name, "") if f.kind != "bool" else request.form.get(f.name) in ("1", "on")
                for f in spec.fields}
        return _render(kind, echo, row=owned(db, KIND_MODEL[kind], g.user, rid), error=_nice_error(spec, e), status=400)
    return redirect(_back(kind, row))


@bp.route("/<kind>/<rid>/delete", methods=["GET", "POST"])
@login_required
def remove(kind, rid):
    spec = _form_or_404(kind)
    db = get_db()
    row = owned(db, KIND_MODEL[kind], g.user, rid)
    parent_back = _default_back(kind, None, {k: getattr(row, k, None)
                                             for k in ("course_id", "project_id", "application_id")})
    back = safe_next(request.values.get("next")) or parent_back
    if str(row.id) in back:                       # don't go back to the page of the thing we just deleted
        back = parent_back if str(row.id) not in parent_back else url_for("views.home")
        if kind == "course":
            back = url_for("views.study")
        if kind == "project":
            back = url_for("views.research")
        if kind == "application":
            back = url_for("career.applications")
    if request.method == "GET":
        return render_template("edit_delete.html", kind=kind, spec=spec, name=getattr(row, spec.title_field, ""),
                               warning=DELETE_WARNING.get(kind, ""), back=back,
                               cancel=safe_next(request.values.get("next")) or _default_back(kind, row))
    R.delete(db, g.user, kind, [row.id])
    return redirect(back)


def _quick_reply(ok_message: str = "Saved", undo: dict | None = None):
    if request.headers.get("X-Requested-With") == "fetch":
        version = get_db().scalar(select(User.data_version).where(User.id == g.user.id))
        return jsonify(ok=True, message=ok_message, version=version, undo=undo)
    return redirect(safe_next(request.form.get("next")) or _referrer() or url_for("views.home"))


def _referrer() -> str | None:
    """The page the form was on, if it's one of ours."""
    from urllib.parse import urlsplit
    ref = urlsplit(request.referrer or "")
    if ref.netloc and ref.netloc != request.host:
        return None
    return safe_next(ref.path + (f"?{ref.query}" if ref.query else ""))


@bp.post("/<kind>/<rid>/set")
@login_required
def quick_set(kind, rid):
    if kind not in QUICK and kind not in MOVABLE:
        abort(404)
    db = get_db()
    allowed = QUICK.get(kind, {})
    move = request.form.get("move")
    undo, message = None, "Saved"
    try:
        if move in ("up", "down") and kind in MOVABLE:
            _move(db, kind, rid, move)
            undo, message = {"move": "down" if move == "up" else "up"}, "Moved"
        else:
            data = {}
            for k, values in allowed.items():
                if k in request.form:
                    raw = request.form[k]
                    if raw not in values:
                        raise Invalid(f"{k}: not one of the options.")
                    data[k] = (raw == "true") if k == "reviewed" else (int(raw) if k == "rating" and raw else (None if raw == "" else raw))
            if not data:
                raise Invalid("Nothing to change.")
            target = owned(db, KIND_MODEL[kind], g.user, rid)
            before = {k: getattr(target, k) for k in data}
            R.save(db, g.user, kind, [R.KINDS[kind].schema(id=target.id, **data)])
            undo = {k: ("true" if v else "false") if isinstance(v, bool) else ("" if v is None else str(v)) for k, v in before.items()}
            message = _said(kind, data)
    except (Invalid, ValidationError) as e:
        db.rollback()
        msg = e.message if isinstance(e, Invalid) else "That value isn't allowed."
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify(ok=False, error=msg), 400
        return render_template("error.html", message=msg), 400
    return _quick_reply(message, undo)


def _said(kind: str, data: dict) -> str:
    """'Milestone marked done' and friends, for the toast."""
    noun = FORMS[kind].noun.capitalize()
    if "status" in data:
        return f"{noun} marked {STATUS_WORDS.get(data['status'], data['status'].replace('_', ' ')).lower()}"
    if "reviewed" in data:
        return f"{noun} marked as {'reviewed' if data['reviewed'] else 'not reviewed'}"
    if "rating" in data:
        return f"Rated {data['rating']} of 5" if data["rating"] else "Rating removed"
    return "Saved"


def _next_position(db, kind: str, data: dict) -> int:
    from sqlalchemy import func
    model, scope = MOVABLE[kind]
    q = select(func.max(model.position)).where(model.user_id == g.user.id)
    if scope:
        try:
            q = q.where(getattr(model, scope) == uuid.UUID(str(data.get(scope))))
        except ValueError:
            return 0                                   # records.save will refuse the missing/bad id anyway
    last = db.scalar(q)
    return 0 if last is None else last + 1


def _move(db, kind: str, rid, direction: str) -> None:
    """Swap with the neighbour above or below (within the same project / course)."""
    model, scope = MOVABLE[kind]
    row = owned(db, model, g.user, rid)
    q = select(model).where(model.user_id == g.user.id)
    if scope:
        q = q.where(getattr(model, scope) == getattr(row, scope))
    order = [model.position, model.target_on.nulls_last()] if model is Milestone else [model.position]
    order.append(getattr(model, "title", None) or model.name)
    rows = list(db.scalars(q.order_by(*order)))
    for i, r in enumerate(rows):                 # make positions 0..n-1 first, so swapping always works
        r.position = i
    i = rows.index(row)
    j = i - 1 if direction == "up" else i + 1
    if 0 <= j < len(rows):
        rows[i].position, rows[j].position = rows[j].position, rows[i].position
    db.commit()


@bp.post("/topic/<rid>/practice")
@login_required
def practice(rid):
    db = get_db()
    try:
        mastery = int(request.form.get("mastery", ""))
        weak = request.form.get("weak_point", "").strip()[:2000] or None
        R.review_topic(db, g.user, rid, mastery, weak_point=weak)
    except (ValueError, Invalid) as e:
        db.rollback()
        msg = e.message if isinstance(e, Invalid) else "Pick 0, 1, 2 or 3."
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify(ok=False, error=msg), 400
        return render_template("error.html", message=msg), 400
    return _quick_reply("Recorded")


@bp.post("/paper/<rid>/unlink")
@login_required
def unlink_paper(rid):
    db = get_db()
    pid = request.form.get("project_id", "")
    try:
        R.save(db, g.user, "paper", [R.PaperIn(id=owned(db, KIND_MODEL["paper"], g.user, rid).id, unlink_project_id=pid)])
    except (Invalid, ValidationError):
        db.rollback()
        abort(400)
    return _quick_reply("Removed")
