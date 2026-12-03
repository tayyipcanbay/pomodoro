import re
from zoneinfo import available_timezones

from flask import Blueprint, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import select
from flask_wtf.csrf import CSRFError
from markupsafe import Markup

from app import oauth, plans, render
from app.paging import paginate, tab_link
from app.auth import login_required
from app.db import get_db
from app.models import GRADE_SCALES, Project
from app.services import overview as O
from app.services.common import Invalid, NotFound, owned

bp = Blueprint("views", __name__)

# Markdown for notes: raw HTML in the text is escaped, unsafe link schemes (javascript: …) are refused.
TIMEZONES = sorted(available_timezones())


@bp.app_template_filter("md")
def md(text: str):
    return render.markdown(text)


@bp.app_template_filter("label")
def label(value) -> str:
    """exam_registered → Exam registered"""
    return str(value or "").replace("_", " ").capitalize()


@bp.app_template_filter("dmy")
def dmy(value) -> str:
    """2026-11-23 → 23.11.2026"""
    if not value:
        return ""
    y, m, d = str(value)[:10].split("-")
    return f"{d}.{m}.{y}"


@bp.app_template_filter("n")
def n(value) -> str:
    """6.0 → 6, 2.70 → 2.7, None → –"""
    if value is None:
        return "–"
    x = round(float(value), 2)
    return str(int(x)) if x == int(x) else f"{x:g}"


@bp.app_template_filter("duration")
def duration(minutes) -> Markup:
    """Focus time in words, number in bold: 20 → <b>20</b> minutes, 60 → <b>1</b> hour, 160 → <b>2.7</b> hours."""
    m = round(float(minutes or 0))
    if m < 60:
        return Markup("<b>{}</b> minute{}").format(m, "" if m == 1 else "s")
    h = n(round(m / 60, 1))
    return Markup("<b>{}</b> hour{}").format(h, "" if h == "1" else "s")


@bp.app_template_filter("grade")
def grade(value) -> str:
    """Grades read as grades: 3 → 3.0, 1.7 → 1.7 (scales up to 10); percentages and points stay as numbers."""
    if value is None:
        return "–"
    x = float(value)
    return f"{x:.1f}" if 0 <= x <= 10 else n(value)


@bp.app_template_filter("numbered")
def numbered(title: str, number) -> str:
    """'Runge–Kutta' + 3 → '3. Runge–Kutta', but 'Sheet 3: stability' stays as it is."""
    if number is None or re.search(rf"\b{int(number)}\b", title or ""):
        return title
    return f"{number}. {title}"


@bp.app_template_filter("days")
def days(d) -> str:
    """Days from today as words: today, tomorrow, in 5 days, 2 days late."""
    if d is None:
        return ""
    if d == 0:
        return "today"
    if d == 1:
        return "tomorrow"
    if d == -1:
        return "1 day late"
    return f"in {d} days" if d > 0 else f"{-d} days late"


@bp.app_context_processor
def _plugin():
    from flask import current_app
    mk = current_app.config["PLUGIN_MARKETPLACE"]
    return {"plugin_marketplace": mk, "plugin_repo_url": f"https://github.com/{mk}",
            "plugin_marketplace_name": current_app.config["PLUGIN_MARKETPLACE_NAME"]}


@bp.app_context_processor
def _live():
    def data_version() -> int:
        """The user's change counter right now (read fresh: it may have moved during this request)."""
        from app.models import User
        return get_db().scalar(select(User.data_version).where(User.id == g.user.id)) or 0
    return {"data_version": data_version}


@bp.get("/api/changes")
def changes():
    """Polled by open pages: the change counter. Tiny on purpose (one indexed read, no body to speak of)."""
    if g.user is None:
        return jsonify(error="login required"), 401
    from app.models import User
    v = get_db().scalar(select(User.data_version).where(User.id == g.user.id)) or 0
    return jsonify(v=v)


@bp.app_errorhandler(NotFound)
def not_found_row(e):
    return render_template("error.html", message="Not found."), 404


# ---------- pages ----------

@bp.get("/")
def home():
    from flask import current_app, session
    if g.user is None:
        return render_template("landing.html", request_email=current_app.config["REQUEST_EMAIL"])
    from app.services.onboarding import steps
    db = get_db()
    start = steps(db, g.user)
    return render_template("today.html", deadlines=O.deadlines(db, g.user, days_ahead=14),
                           reviews=O.due_reviews(db, g.user, limit=20), start=start,
                           start_left=sum(1 for s in start if not s["done"]), welcome=session.pop("welcome", False),
                           mcp_url=oauth.resource_url())


@bp.get("/guide")
@login_required
def guide():
    return render_template("guide.html", mcp_url=oauth.resource_url())


STUDY_VIEWS = (("ongoing", "Ongoing"), ("tree", "Tree"), ("blocks", "Blocks"), ("terms", "Terms"))


def remember(key: str, value: str) -> None:
    """Keep a view choice on the account, so it follows the user to other devices."""
    prefs = dict(g.user.ui_prefs or {})
    if prefs.get(key) != value:
        prefs[key] = value
        g.user.ui_prefs = prefs
        get_db().commit()


@bp.get("/study")
@login_required
def study():
    db = get_db()
    names = dict(STUDY_VIEWS)
    view = request.args.get("view")
    if view in names:
        remember("study_view", view)
    else:
        view = (g.user.ui_prefs or {}).get("study_view")
        view = view if view in names else "ongoing"
    cur = O.curriculum(db, g.user)
    projects = [p for p in O.projects(db, g.user) if p["status"] in ("active", "paused", "idea")]
    views = [(k, label, None, url_for("views.study", view=k)) for k, label in STUDY_VIEWS]
    all_courses = [c for r in cur["requirements"] for c in r["courses"]] + cur["unassigned"]
    by_course = {}
    for p in O.projects(db, g.user):
        if p.get("course_id"):
            by_course.setdefault(p["course_id"], []).append(p)
    return render_template("study.html", cur=cur, courses=O.active_courses(db, g.user), projects=projects,
                           planned=[c for c in all_courses if c["status"] == "planned" and not c["archived"]],
                           terms=O.terms_view(db, g.user) if view == "terms" else [], view=view, views=views,
                           projects_by_course=by_course, gpa=O.gpa_scenario(db, g.user),
                           reviews=O.due_reviews(db, g.user, limit=40), deadlines=O.deadlines(db, g.user, days_ahead=45))


@bp.get("/study/courses/<cid>")
@login_required
def course(cid):
    db = get_db()
    d = O.course_detail(db, g.user, cid)
    tab = request.args.get("tab") if request.args.get("tab") in ("topics", "notes", "log") else "topics"
    counts = {"topics": len(d["topics"]), "notes": len(d["notes"]), "log": O.log_count(db, g.user, course_id=d["course"]["id"])}
    tabs = [(k, label, counts[k], tab_link("tab", None if k == "topics" else k))
            for k, label in (("topics", "Topics"), ("notes", "Notes"), ("log", "Log"))]
    topic_filter = request.args.get("show") if request.args.get("show") in ("due", "weak") else None
    filters = [(None, "All", len(d["topics"])), ("due", "Review now", sum(1 for t in d["topics"] if t["due"])),
               ("weak", "Not solid yet", sum(1 for t in d["topics"] if (t["mastery"] or 0) <= 1))]
    topic_tabs = [(k, label, n, tab_link("show", k, anchor="topics")) for k, label, n in filters]
    topics = [t for t in d["topics"] if topic_filter is None or (topic_filter == "due" and t["due"])
              or (topic_filter == "weak" and (t["mastery"] or 0) <= 1)]
    return render_template("course.html", d=d, tab=tab, tabs=tabs, counts=counts, topics=topics,
                           topic_tabs=topic_tabs, topic_filter=topic_filter)


@bp.get("/research")
@login_required
def research():
    db = get_db()
    counts = O.paper_counts(db, g.user)
    shelf = request.args.get("shelf") if request.args.get("shelf") in ("reading", "to_read") else (
        "reading" if counts.get("reading") or not counts.get("to_read") else "to_read")
    shelves = [(k, label, counts.get(k, 0), tab_link("shelf", k, anchor="papers"))
               for k, label in (("reading", "Reading"), ("to_read", "To read"))]
    return render_template("research.html", projects=O.projects(db, g.user), shelf=shelf, shelves=shelves,
                           papers=O.papers(db, g.user, status=shelf, limit=6), shelf_total=counts.get(shelf, 0))


@bp.get("/research/projects/<pid>")
@login_required
def project(pid):
    db = get_db()
    d = O.project_detail(db, g.user, pid)
    keys = (("roadmap", "Roadmap"), ("log", "Log"), ("experiments", "Experiments"), ("papers", "Papers"), ("notes", "Notes"))
    tab = request.args.get("tab") if request.args.get("tab") in dict(keys) else "roadmap"
    counts = {"roadmap": None, "log": O.log_count(db, g.user, project_id=d["project"]["id"]),
              "experiments": len(d["experiments"]), "papers": len(d["papers"]), "notes": len(d["notes"])}
    tabs = [(k, label, counts[k], tab_link("tab", None if k == "roadmap" else k)) for k, label in keys]
    return render_template("project.html", d=d, tab=tab, tabs=tabs, counts=counts)


@bp.get("/research/papers")
@login_required
def papers():
    db = get_db()
    status = request.args.get("status")
    if status not in ("to_read", "reading", "read", "skipped"):
        status = None
    q = request.args.get("q", "").strip()[:200] or None
    project = None
    if request.args.get("project"):
        try:
            project = owned(db, Project, g.user, request.args["project"])
        except NotFound:
            project = None
    pid = project.id if project else None
    counts = O.paper_counts(db, g.user, project_id=pid, search=q)
    p = paginate(counts.get(status, 0) if status else counts["all"], 15)
    keep = ("q", "project")
    tabs = [(k, label, counts.get(k or "all", 0), tab_link("status", k, keep))
            for k, label in ((None, "All"), ("reading", "Reading"), ("to_read", "To read"), ("read", "Read"), ("skipped", "Skipped"))
            if k != "skipped" or counts.get("skipped")]
    projects = db.execute(select(Project.id, Project.title).where(Project.user_id == g.user.id).order_by(Project.title)).all()
    return render_template("papers.html", papers=O.papers(db, g.user, status=status, project_id=pid, search=q, limit=p["per"],
                                                          offset=p["offset"]),
                           status=status, tabs=tabs, p=p, q=q or "", project=project, projects=projects)


SEARCH_GROUPS = (("courses", "Courses"), ("topics", "Topics"), ("projects", "Projects"), ("milestones", "Milestones"),
                 ("notes", "Notes"), ("papers", "Papers"), ("deadlines", "Deadlines"), ("sessions", "Sessions"), ("terms", "Terms"))


def _search_link(group: str, x: dict) -> str:
    here = url_for("views.search", q=request.args.get("q", ""))
    return {
        "courses": lambda: url_for("views.course", cid=x["id"]),
        "topics": lambda: url_for("views.course", cid=x["course_id"]) + f"#t-{x['id']}",
        "projects": lambda: url_for("views.project", pid=x["id"]),
        "milestones": lambda: url_for("views.project", pid=x["project_id"]) + f"#m-{x['id']}",
        "notes": lambda: url_for("views.note", nid=x["id"]),
        "papers": lambda: url_for("edit.change", kind="paper", rid=x["id"], next=here),
        "deadlines": lambda: url_for("edit.change", kind="deadline", rid=x["id"], next=here),
        "sessions": lambda: url_for("plan.edit", sid=x["id"], next=here),
        "terms": lambda: url_for("edit.change", kind="term", rid=x["id"], next=here),
    }[group]()


@bp.get("/search")
@login_required
def search():
    from app.services.lookup import search as find
    q = request.args.get("q", "").strip()[:200]
    groups, error = [], None
    if q:
        try:
            found = find(get_db(), g.user, q, limit=12)
            groups = [(label, [{**x, "url": _search_link(key, x)} for x in found[key]]) for key, label in SEARCH_GROUPS if key in found]
        except Invalid as e:
            error = str(e)
    return render_template("search.html", q=q, groups=groups, error=error, total=sum(len(xs) for _, xs in groups))


@bp.get("/notes/<nid>")
@login_required
def note(nid):
    from app.notes_web import KIND_LABEL
    return render_template("note.html", n=O.note(get_db(), g.user, nid), kinds=KIND_LABEL)


@bp.get("/log")
@login_required
def log():
    from app.models import LOG_TYPE
    from app.notes_web import _parents, _split_parent
    db = get_db()
    parent = request.args.get("parent", "")
    course_id, project_id = _split_parent(parent)
    kind = request.args.get("type") if request.args.get("type") in LOG_TYPE else None
    total = O.log_count(db, g.user, course_id=course_id, project_id=project_id, kind=kind)
    p = paginate(total, 20)
    entries = O.log_entries(db, g.user, course_id=course_id, project_id=project_id, kind=kind, limit=p["per"], offset=p["offset"])
    courses, projects = _parents(db)
    from app.services.chains import chains
    return render_template("log.html", entries=entries, time=O.study_time(db, g.user, 14), p=p, parent=parent, kind=kind,
                           chains=chains(db, g.user),
                           types=LOG_TYPE, courses=courses, projects=projects, filtered=bool(course_id or project_id or kind))


@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    db = get_db()
    p = O.profile(db, g.user)
    error = None
    if request.method == "POST":
        f = request.form
        tz = f.get("timezone", "")
        scale = f.get("grade_scale", "")
        try:
            total = _opt_num(f.get("total_credits"), 0, 1000)
            target = _opt_num(f.get("gpa_target"), 0, 1000)
            passing = _opt_num(f.get("passing_grade"), 0, 1000)
        except ValueError:
            total = target = passing = None
            error = "Numbers only in the credit and grade fields."
        if not error and tz not in TIMEZONES:
            error = "Pick a timezone from the list."
        if not error and scale not in GRADE_SCALES:
            error = "Pick a grade scale from the list."
        if not error:
            p.institution = f.get("institution", "").strip()[:200]
            p.programme = f.get("programme", "").strip()[:200]
            p.total_credits, p.gpa_target, p.passing_grade = total, target, passing
            p.grade_scale = scale
            p.context = f.get("context", "")[:20000]
            g.user.timezone = tz
            db.commit()
            return redirect(url_for("views.settings", saved=1))
    return render_template("settings.html", p=p, timezones=TIMEZONES, scales=O.GRADE_SCALE_LABEL, error=error,
                           saved=request.args.get("saved") == "1", revoked=request.args.get("revoked") == "1",
                           connections=oauth.connections(db, g.user), mcp_url=oauth.resource_url(),
                           usage=plans.usage(db, g.user))


def _opt_num(value, lo, hi):
    value = (value or "").strip().replace(",", ".")
    if not value:
        return None
    x = float(value)
    if not lo <= x <= hi:
        raise ValueError
    return round(x, 2)


# Not /healthz: Cloud Run answers some paths ending in "z" itself, so they never reach the app.
@bp.get("/health")
def health():
    return {"ok": True}


@bp.app_errorhandler(CSRFError)
def csrf_error(e):
    if request.path.startswith("/api/"):
        return jsonify(error="security token missing or expired, reload the page"), 400
    return render_template("error.html", message="This form expired. Go back, reload the page and try again."), 400


@bp.app_errorhandler(500)
def server_error(e):
    if request.path.startswith("/api/"):
        return jsonify(error="Something went wrong on the server. Try again in a moment."), 500
    return render_template("error.html", title="Something went wrong",
                           message="That didn't work on our side. Try again in a moment; if it keeps happening, tell the admin."), 500


@bp.app_errorhandler(404)
def not_found(e):
    if request.path.startswith("/api/"):
        return jsonify(error="not found"), 404
    return render_template("error.html", message="Page not found."), 404
