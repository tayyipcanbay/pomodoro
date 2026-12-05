"""Read-only views for the website: curriculum, courses, projects, log, deadlines, study time."""

from collections import defaultdict
from datetime import date, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DB

from app.models import (APPLICATION_CLOSED_STATUS, Application, Course, Deadline, Experiment, Interval, LogEntry,
                        Milestone, Note, Paper, Profile, Project, ProjectPaper, Requirement, Term, Topic, User)
from app.colors import course_color
from app.services.common import iso, num, owned, today, tz

IN_PROGRESS = ("active", "exam_registered")
GRADE_SCALE_LABEL = {"de_1_5": "German 1.0–5.0 (lower is better)", "us_4": "GPA 4.0 (higher is better)",
                     "percent": "Percent", "custom": "Custom"}


def profile(db: DB, user: User) -> Profile:
    p = db.get(Profile, user.id)
    if p is None:
        p = Profile(user_id=user.id)
        db.add(p)
        db.commit()
    return p


def gpa(courses: list[Course]) -> dict:
    """Credit-weighted average over passed, graded courses that count."""
    graded = [c for c in courses if c.status == "passed" and c.counts_for_gpa and c.grade is not None and (c.credits or 0) > 0]
    credits = sum((c.credits for c in graded), Decimal(0))
    if not credits:
        return {"value": None, "credits": 0}
    value = sum((c.grade * c.credits for c in graded), Decimal(0)) / credits
    return {"value": float(round(value, 3)), "credits": float(credits)}


# Per-scale bounds for the GPA scenario calculator: best grade, worst still-passing grade, input step.
GPA_BOUNDS = {
    "de_1_5": {"best": 1.0, "pass": 4.0, "step": 0.1, "lower_better": True},
    "us_4": {"best": 4.0, "pass": 1.0, "step": 0.1, "lower_better": False},
    "percent": {"best": 100.0, "pass": 50.0, "step": 1.0, "lower_better": False},
}


def gpa_scenario(db: DB, user: User) -> dict:
    """Everything the Study-page GPA calculator needs: current standing plus the remaining
    courses, so it can work out the average still needed to reach a target."""
    p = profile(db, user)
    courses = db.scalars(select(Course).where(Course.user_id == user.id)).all()
    graded = [c for c in courses if c.status == "passed" and c.counts_for_gpa and c.grade is not None and (c.credits or 0) > 0]
    remaining = [c for c in courses
                 if c.counts_for_gpa and c.grade is None and (c.credits or 0) > 0
                 and c.status in ("planned", "active", "exam_registered")]
    cur = gpa(courses)
    return {
        "scale": p.grade_scale,
        "bounds": GPA_BOUNDS.get(p.grade_scale),             # None for a custom scale
        "target": num(p.gpa_target),
        "current": cur["value"],
        "graded_credits": cur["credits"],
        "graded_points": float(sum((c.grade * c.credits for c in graded), Decimal(0))),
        "remaining": [{"name": c.name, "credits": float(c.credits)} for c in sorted(remaining, key=lambda c: c.name)],
    }


def current_term(db: DB, user: User) -> Term | None:
    d = today(user)
    return db.scalar(select(Term).where(Term.user_id == user.id, Term.starts_on <= d, Term.ends_on >= d)
                     .order_by(Term.starts_on.desc()))


# ---------- study ----------

def curriculum(db: DB, user: User) -> dict:
    p = profile(db, user)
    reqs = db.scalars(select(Requirement).where(Requirement.user_id == user.id).order_by(Requirement.position, Requirement.name)).all()
    courses = db.scalars(select(Course).where(Course.user_id == user.id)).all()
    by_req = defaultdict(list)
    for c in courses:
        by_req[c.requirement_id].append(c)

    def sums(cs):
        done = sum(((c.credits or 0) for c in cs if c.status == "passed"), Decimal(0))
        now_ = sum(((c.credits or 0) for c in cs if c.status in IN_PROGRESS), Decimal(0))
        planned = sum(((c.credits or 0) for c in cs if c.status == "planned"), Decimal(0))
        return done, now_, planned

    rows = []
    for r in reqs:
        done, now_, planned = sums(by_req.get(r.id, []))
        req = r.required_credits or Decimal(0)
        rows.append({
            "id": str(r.id), "name": r.name, "required": num(req), "done": num(done), "in_progress": num(now_),
            "planned": num(planned), "left": num(max(req - done - now_, Decimal(0))), "notes": r.notes,
            "courses": [_course_brief(c) for c in sorted(by_req.get(r.id, []), key=lambda c: (c.status != "active", c.name))],
        })
    unassigned = by_req.get(None, [])
    done, now_, planned = sums(courses)
    total = p.total_credits
    return {
        "profile": {"institution": p.institution, "programme": p.programme, "total_credits": num(total),
                    "grade_scale": p.grade_scale, "grade_scale_label": GRADE_SCALE_LABEL.get(p.grade_scale, ""),
                    "gpa_target": num(p.gpa_target)},
        "requirements": rows,
        "unassigned": [_course_brief(c) for c in sorted(unassigned, key=lambda c: c.name)],
        "totals": {"done": num(done), "in_progress": num(now_), "planned": num(planned),
                   "left": num(max((total or 0) - done - now_, Decimal(0))) if total else None},
        "gpa": gpa(courses),
    }


def terms_view(db: DB, user: User) -> list[dict]:
    """Courses grouped by term (newest first), with credits and a GPA per term. Courses without a term come last."""
    d = today(user)
    terms = db.scalars(select(Term).where(Term.user_id == user.id).order_by(Term.starts_on.desc().nulls_last(), Term.name.desc())).all()
    courses = db.scalars(select(Course).where(Course.user_id == user.id).order_by(Course.name)).all()
    by_term = defaultdict(list)
    for c in courses:
        by_term[c.term_id].append(c)
    out = []
    for t in [*terms, None]:
        cs = by_term.get(t.id if t else None, [])
        if t is None and not cs:
            continue
        passed = sum(((c.credits or 0) for c in cs if c.status == "passed"), Decimal(0))
        now_ = sum(((c.credits or 0) for c in cs if c.status in IN_PROGRESS), Decimal(0))
        out.append({
            "id": str(t.id) if t else None, "name": t.name if t else "No term",
            "starts_on": iso(t.starts_on) if t else None, "ends_on": iso(t.ends_on) if t else None,
            "current": bool(t and t.starts_on and t.ends_on and t.starts_on <= d <= t.ends_on),
            "courses": [_course_brief(c) for c in sorted(cs, key=lambda c: (c.status not in IN_PROGRESS, c.name))],
            "passed": num(passed), "in_progress": num(now_), "gpa": gpa(cs)["value"],
        })
    return out


def _course_brief(c: Course) -> dict:
    return {"id": str(c.id), "name": c.name, "credits": num(c.credits), "status": c.status, "grade": num(c.grade),
            "exam_date": iso(c.exam_date), "risk": c.risk, "color": course_color(c.id, c.color),
            "term_id": str(c.term_id) if c.term_id else None, "archived": c.archived}


def active_courses(db: DB, user: User) -> list[dict]:
    d = today(user)
    courses = db.scalars(select(Course).where(Course.user_id == user.id, Course.status.in_(IN_PROGRESS), Course.archived.is_(False))
                         .order_by(Course.exam_date.nulls_last(), Course.name)).all()
    ids = [c.id for c in courses]
    stats = {cid: (avg, total, due) for cid, avg, total, due in db.execute(
        select(Topic.course_id, func.avg(Topic.mastery), func.count(),
               func.count().filter(Topic.next_review <= d))
        .where(Topic.user_id == user.id, Topic.course_id.in_(ids)).group_by(Topic.course_id))} if ids else {}
    out = []
    for c in courses:
        avg, total, due = stats.get(c.id, (None, 0, 0))
        out.append({**_course_brief(c), "mode": c.mode, "exam_type": c.exam_type,
                    "avg_mastery": round(float(avg), 2) if avg is not None else None,
                    "topics": total, "due_reviews": due,
                    "days_to_exam": (c.exam_date - d).days if c.exam_date else None})
    return out


def course_detail(db: DB, user: User, course_id) -> dict:
    c = owned(db, Course, user, course_id)
    d = today(user)
    topics = db.scalars(select(Topic).where(Topic.user_id == user.id, Topic.course_id == c.id)
                        .order_by(Topic.week.nulls_last(), Topic.position, Topic.name)).all()
    term = db.get(Term, c.term_id) if c.term_id else None
    req = db.get(Requirement, c.requirement_id) if c.requirement_id else None
    return {
        "course": {**_course_brief(c), "code": c.code, "mode": c.mode, "exam_type": c.exam_type, "attempt": c.attempt,
                   "lecturer": c.lecturer, "materials_url": c.materials_url, "notes": c.notes,
                   "counts_for_gpa": c.counts_for_gpa, "term": term.name if term else "", "requirement": req.name if req else ""},
        "topics": [{"id": str(t.id), "name": t.name, "week": t.week, "mastery": t.mastery, "exam_weight": t.exam_weight,
                    "next_review": iso(t.next_review), "due": bool(t.next_review and t.next_review <= d),
                    "weak_points": t.weak_points} for t in topics],
        "deadlines": deadlines(db, user, course_id=c.id),
        "notes": notes_list(db, user, course_id=c.id),
        "log": log_entries(db, user, course_id=c.id, limit=15),
        "minutes": minutes_total(db, user, course_id=c.id),
    }


def due_reviews(db: DB, user: User, limit: int = 12) -> list[dict]:
    d = today(user)
    rows = db.execute(select(Topic, Course.name).join(Course, (Course.id == Topic.course_id) & (Course.user_id == user.id))
                      .where(Topic.user_id == user.id, Topic.next_review <= d)
                      .order_by(Topic.next_review, Topic.mastery).limit(limit)).all()
    return [{"id": str(t.id), "name": t.name, "course": cname, "course_id": str(t.course_id), "mastery": t.mastery,
             "next_review": iso(t.next_review)} for t, cname in rows]


# ---------- research ----------

def projects(db: DB, user: User) -> list[dict]:
    rows = db.scalars(select(Project).where(Project.user_id == user.id)
                      .order_by((Project.status == "active").desc(), Project.target_on.nulls_last(), Project.title)).all()
    ids = [p.id for p in rows]
    ms = defaultdict(list)
    if ids:
        for m in db.scalars(select(Milestone).where(Milestone.user_id == user.id, Milestone.project_id.in_(ids))
                            .order_by(Milestone.position, Milestone.target_on.nulls_last())):
            ms[m.project_id].append(m)
    out = []
    for p in rows:
        m = ms.get(p.id, [])
        nxt = next((x for x in m if x.status in ("planned", "in_progress")), None)
        out.append({"id": str(p.id), "title": p.title, "kind": p.kind, "status": p.status, "target_on": iso(p.target_on),
                    "course_id": str(p.course_id) if p.course_id else None, "color": course_color(p.id, ""),
                    "supervisor": p.supervisor,
                    "milestones_done": sum(x.status == "done" for x in m),
                    "milestones_total": sum(x.status != "dropped" for x in m),
                    "next_milestone": {"title": nxt.title, "target_on": iso(nxt.target_on)} if nxt else None})
    return out


def project_detail(db: DB, user: User, project_id) -> dict:
    p = owned(db, Project, user, project_id)
    milestones = db.scalars(select(Milestone).where(Milestone.user_id == user.id, Milestone.project_id == p.id)
                            .order_by(Milestone.position, Milestone.target_on.nulls_last())).all()
    exps = db.scalars(select(Experiment).where(Experiment.user_id == user.id, Experiment.project_id == p.id)
                      .order_by(Experiment.created_at.desc())).all()
    papers = db.execute(select(Paper, ProjectPaper.why_relevant)
                        .join(ProjectPaper, (ProjectPaper.paper_id == Paper.id) & (ProjectPaper.user_id == user.id))
                        .where(Paper.user_id == user.id, ProjectPaper.project_id == p.id).order_by(Paper.year.desc().nulls_last())).all()
    course = db.get(Course, p.course_id) if p.course_id else None
    return {
        "project": {"id": str(p.id), "title": p.title, "kind": p.kind, "status": p.status, "question": p.question,
                    "supervisor": p.supervisor, "collaborators": p.collaborators, "starts_on": iso(p.starts_on),
                    "target_on": iso(p.target_on), "links": [l for l in (p.links or []) if isinstance(l, dict)],
                    "course": {"id": str(course.id), "name": course.name} if course else None},
        "milestones": [{"id": str(m.id), "title": m.title, "description": m.description, "status": m.status,
                        "target_on": iso(m.target_on), "done_on": iso(m.done_on)} for m in milestones],
        "experiments": [{"id": str(e.id), "title": e.title, "status": e.status, "hypothesis": e.hypothesis,
                         "result": e.result, "results_url": e.results_url} for e in exps],
        "papers": [_paper(x, why) for x, why in papers],
        "deadlines": deadlines(db, user, project_id=p.id),
        "notes": notes_list(db, user, project_id=p.id),
        "log": log_entries(db, user, project_id=p.id, limit=20),
        "minutes": minutes_total(db, user, project_id=p.id),
    }


def _paper(x: Paper, why: str = "") -> dict:
    return {"id": str(x.id), "title": x.title, "authors": x.authors, "year": x.year, "venue": x.venue, "url": x.url,
            "doi": x.doi, "status": x.status, "rating": x.rating, "summary": x.summary, "tags": list(x.tags or []),
            "why_relevant": why}


def _papers_query(user: User, project_id=None, search: str | None = None):
    q = select(Paper).where(Paper.user_id == user.id)
    if project_id:
        q = q.join(ProjectPaper, (ProjectPaper.paper_id == Paper.id) & (ProjectPaper.user_id == user.id)
                   ).where(ProjectPaper.project_id == project_id)
    if search:
        like = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        q = q.where(Paper.title.ilike(like, escape="\\") | Paper.authors.ilike(like, escape="\\"))
    return q


def papers(db: DB, user: User, status: str | None = None, project_id=None, search: str | None = None,
           limit: int = 300, offset: int = 0) -> list[dict]:
    q = _papers_query(user, project_id, search)
    if status:
        q = q.where(Paper.status == status)
    q = q.order_by((Paper.status == "reading").desc(), Paper.created_at.desc(), Paper.id).limit(limit).offset(offset)
    return [_paper(x) for x in db.scalars(q)]


def paper_counts(db: DB, user: User, project_id=None, search: str | None = None) -> dict:
    """How many papers per reading status (plus 'all'), with the same project/search filter."""
    sub = _papers_query(user, project_id, search).subquery()
    counts = dict(db.execute(select(sub.c.status, func.count()).group_by(sub.c.status)).all())
    return {**counts, "all": sum(counts.values())}


# ---------- shared ----------

def _application_deadlines(db: DB, user: User, d: date, days_ahead: int | None) -> list[dict]:
    """An application's one deadline, read into the same shape deadline_item() renders, with a `source`
    marker so the template links to the application instead of the deadline editor (docs/career-plan.md §2.5).
    Its "done" state is the application's status, not a separate todo/done, so it carries no quick-toggle."""
    q = select(Application).where(Application.user_id == user.id, Application.deadline.is_not(None),
                                  Application.status.not_in(APPLICATION_CLOSED_STATUS))
    if days_ahead is not None:
        q = q.where(Application.deadline <= d + timedelta(days=days_ahead))
    return [{"id": str(a.id), "title": f"{a.organisation} — {a.position}", "type": "application",
             "due_on": a.deadline, "due_time": None, "confirmed": True, "status": "todo", "notes": "",
             "source": "application"} for a in db.scalars(q)]


def deadlines(db: DB, user: User, course_id=None, project_id=None, days_ahead: int | None = None) -> list[dict]:
    d = today(user)
    q = select(Deadline).where(Deadline.user_id == user.id)
    if course_id:
        q = q.where(Deadline.course_id == course_id)
    if project_id:
        q = q.where(Deadline.project_id == project_id)
    if days_ahead is not None:
        q = q.where(Deadline.due_on <= d + timedelta(days=days_ahead),
                    (Deadline.due_on >= d) | Deadline.status.in_(("todo", "in_progress")))
    q = q.where(Deadline.status != "done") if days_ahead is not None else q
    rows = [{"id": str(x.id), "title": x.title, "type": x.type, "due_on": x.due_on, "due_time": x.due_time,
             "confirmed": x.confirmed, "status": x.status, "notes": x.notes, "source": "deadline"}
            for x in db.scalars(q.order_by(Deadline.due_on, Deadline.due_time.nulls_first()))]
    if course_id is None and project_id is None:        # applications aren't tied to a course or a project
        rows += _application_deadlines(db, user, d, days_ahead)
    rows.sort(key=lambda r: (r["due_on"], r["due_time"] is not None, r["due_time"] or time.min))   # NULLS FIRST
    return [{**r, "due_on": iso(r["due_on"]), "due_time": r["due_time"].strftime("%H:%M") if r["due_time"] else None,
             "days": (r["due_on"] - d).days} for r in rows[:100]]


def notes_list(db: DB, user: User, course_id=None, project_id=None) -> list[dict]:
    q = select(Note.id, Note.title, Note.kind, Note.number, Note.note_date, Note.status).where(Note.user_id == user.id)
    if course_id:
        q = q.where(Note.course_id == course_id)
    if project_id:
        q = q.where(Note.project_id == project_id)
    return [{"id": str(i), "title": t, "kind": k, "number": n, "date": iso(dt), "status": st}
            for i, t, k, n, dt, st in db.execute(q.order_by(Note.number.nulls_last(), Note.note_date.nulls_last(), Note.title))]


def note(db: DB, user: User, note_id) -> dict:
    n = owned(db, Note, user, note_id)
    parent = db.get(Course, n.course_id) if n.course_id else db.get(Project, n.project_id) if n.project_id else None
    return {"id": str(n.id), "title": n.title, "kind": n.kind, "number": n.number, "date": iso(n.note_date),
            "status": n.status, "source_url": n.source_url, "body": n.body,
            "parent": ({"type": "course" if n.course_id else "project", "id": str(parent.id),
                        "name": getattr(parent, "name", None) or getattr(parent, "title", "")} if parent else None)}


def _log_filter(q, user: User, course_id=None, project_id=None, kind: str | None = None, before: date | None = None):
    q = q.where(LogEntry.user_id == user.id)
    if course_id:
        q = q.where(LogEntry.course_id == course_id)
    if project_id:
        q = q.where(LogEntry.project_id == project_id)
    if kind:
        q = q.where(LogEntry.type == kind)
    if before:
        q = q.where(LogEntry.occurred_on < before)
    return q


def log_count(db: DB, user: User, course_id=None, project_id=None, kind: str | None = None) -> int:
    return db.scalar(_log_filter(select(func.count()).select_from(LogEntry), user, course_id, project_id, kind))


def log_entries(db: DB, user: User, course_id=None, project_id=None, limit: int = 50, before: date | None = None,
                offset: int = 0, kind: str | None = None) -> list[dict]:
    q = (select(LogEntry, Course.name, Project.title, Course.color)
         .outerjoin(Course, (Course.id == LogEntry.course_id) & (Course.user_id == user.id))
         .outerjoin(Project, (Project.id == LogEntry.project_id) & (Project.user_id == user.id)))
    q = _log_filter(q, user, course_id, project_id, kind, before)
    rows = db.execute(q.order_by(LogEntry.occurred_on.desc(), LogEntry.created_at.desc(), LogEntry.id)
                      .limit(limit).offset(offset)).all()
    return [{"id": str(e.id), "occurred_on": iso(e.occurred_on), "title": e.title, "type": e.type, "minutes": e.minutes,
             "score_pct": num(e.score_pct), "takeaways": e.takeaways, "body": e.body, "next_actions": e.next_actions,
             "status": e.status, "reviewed": e.reviewed, "context": cname or ptitle or "",
             "color": course_color(e.course_id or e.project_id, ccolor if e.course_id else ""),
             "course_id": str(e.course_id) if e.course_id else None,
             "project_id": str(e.project_id) if e.project_id else None} for e, cname, ptitle, ccolor in rows]


def minutes_total(db: DB, user: User, course_id=None, project_id=None) -> int:
    q = select(func.coalesce(func.sum(LogEntry.minutes), 0)).where(LogEntry.user_id == user.id)
    if course_id:
        q = q.where(LogEntry.course_id == course_id)
    if project_id:
        q = q.where(LogEntry.project_id == project_id)
    return int(db.scalar(q) or 0)


def study_time(db: DB, user: User, days: int = 14) -> dict:
    """Real focus minutes per day (from timer intervals) for the last `days` days, in the user's timezone."""
    zone = tz(user)
    end = today(user)
    start = end - timedelta(days=days - 1)
    local_day = func.date(func.timezone(str(zone), Interval.started_at))
    rows = db.execute(
        select(local_day, func.sum(func.extract("epoch", Interval.ended_at - Interval.started_at)))
        .where(Interval.user_id == user.id, Interval.kind == "focus", local_day >= start, local_day <= end)
        .group_by(local_day)
    ).all()
    per_day = {d: round(float(s or 0) / 60) for d, s in rows}
    series = [{"date": (start + timedelta(days=i)).isoformat(), "minutes": per_day.get(start + timedelta(days=i), 0)}
              for i in range(days)]
    return {"days": series, "total": sum(x["minutes"] for x in series)}
