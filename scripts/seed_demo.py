"""Fill an account with demo data for local testing: python scripts/seed_demo.py you@gmail.com
Never run against the real database with a real user's email."""
import os
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal, make_engine  # noqa: E402
from app.models import (Course, Deadline, Experiment, Goal, Interval, LogEntry, Milestone, Note, Paper, Profile,  # noqa: E402
                        Project, ProjectPaper, Requirement, Session, Term, Topic, User)


def main(email: str):
    SessionLocal.configure(bind=make_engine(os.environ["DATABASE_URL"]))
    db = SessionLocal()
    u = db.scalar(select(User).where(User.email == email))
    if u is None:
        u = User(google_sub="demo-" + email, email=email, name="Demo")
        db.add(u); db.flush()
    t = date.today()
    prof = db.get(Profile, u.id) or Profile(user_id=u.id)
    prof.institution, prof.programme, prof.total_credits, prof.gpa_target = "TUHH", "MSc Computer Science", 120, Decimal("2.5")
    prof.context = "Max 3 exam attempts. GPA is truncated to one decimal."
    db.add(prof)
    term = Term(user_id=u.id, name="WiSe 26/27", starts_on=date(2026, 10, 1), ends_on=date(2027, 3, 31),
                lectures_start=date(2026, 10, 12), lectures_end=date(2027, 1, 30))
    db.add(term); db.flush()
    reqs = {}
    for i, (name, cp) in enumerate([("Spec I – CSE", 18), ("Spec II – Intelligence", 18), ("Spec III – Math", 18),
                                    ("Spec IV – Subject-specific", 12), ("Core – Research Project", 12),
                                    ("Core – Business", 6), ("Core – NTA", 6), ("Thesis", 30)]):
        r = Requirement(user_id=u.id, name=name, required_credits=cp, position=i); db.add(r); reqs[name] = r
    db.flush()
    passed = [("Spec I – CSE", "Software Engineering", 6, "2.3"), ("Spec I – CSE", "Distributed Systems", 6, "2.7"),
              ("Spec I – CSE", "Compiler Construction", 6, "3.0"), ("Spec II – Intelligence", "Machine Learning", 6, "2.0"),
              ("Spec II – Intelligence", "Deep Learning", 6, "2.7"), ("Spec II – Intelligence", "Pattern Recognition", 6, "3.3"),
              ("Core – Business", "Management Basics", 4, "3.0"), ("Core – NTA", "German A1.1", 2, None)]
    for req, name, cp, grade in passed:
        db.add(Course(user_id=u.id, requirement_id=reqs[req].id, name=name, credits=cp, status="passed",
                      grade=Decimal(grade) if grade else None, counts_for_gpa=grade is not None))
    active = {}
    for req, name, mode, exam, days in [("Spec III – Math", "Advanced Quantum Computing", "self_study", "oral", 72),
                                       ("Spec III – Math", "Constraint Satisfaction", "self_study", "written", 80),
                                       ("Spec III – Math", "Numerical ODEs", "self_study", "written", 65),
                                       ("Spec IV – Subject-specific", "Parallel Systems", "attend", "oral", 70),
                                       ("Spec IV – Subject-specific", "Secure Software Project", "team_project", "project", None),
                                       ("Core – Research Project", "Research Project", "research", "presentation", None)]:
        c = Course(user_id=u.id, term_id=term.id, requirement_id=reqs[req].id, name=name, credits=6 if req != "Core – Research Project" else 12,
                   status="active", mode=mode, exam_type=exam, exam_date=t + timedelta(days=days) if days else None,
                   risk="high" if mode == "self_study" else "low")
        db.add(c); active[name] = c
    db.flush()
    ode = active["Numerical ODEs"]
    for i, (name, m, rev) in enumerate([("Explicit Euler & consistency", 3, 9), ("Runge–Kutta methods", 2, 0), ("Stability regions", 1, -1),
                                        ("Stiffness", 1, 1), ("BDF methods", 0, None), ("Step size control", 0, None)]):
        db.add(Topic(user_id=u.id, course_id=ode.id, name=name, week=i + 1, mastery=m, exam_weight="high" if i in (1, 2) else "medium",
                     next_review=t + timedelta(days=rev) if rev is not None else None))
    db.add(Note(user_id=u.id, course_id=ode.id, title="Runge–Kutta methods", number=3, status="reviewed",
                body="## TL;DR\n- Several stages per step\n- Order conditions via Butcher tableau\n\n## Definitions\n**Explicit RK method** with *s* stages: $k_i = f(t + c_i h, y + h\\sum_j a_{ij} k_j)$\n\n| Method | Order |\n|---|---|\n| Euler | 1 |\n| RK4 | 4 |"))
    db.add_all([Deadline(user_id=u.id, course_id=ode.id, title="Numerical ODEs exam", type="exam", due_on=t + timedelta(days=65)),
                Deadline(user_id=u.id, title="Exam registration closes", type="exam_registration", due_on=t + timedelta(days=5), confirmed=True),
                Deadline(user_id=u.id, course_id=active["Parallel Systems"].id, title="PBL assignment 3", type="submission", due_on=t + timedelta(days=2), confirmed=True)])
    proj = Project(user_id=u.id, course_id=active["Research Project"].id, title="Planted k-SAT, quantum-inspired", status="active",
                   question="How do quantum-inspired heuristics scale on planted random **k-SAT** near the threshold?",
                   supervisor="QUANTUM institute", starts_on=date(2026, 10, 15), target_on=date(2027, 3, 15),
                   links=[{"label": "Repository", "url": "https://github.com/example/ksat"}])
    db.add(proj); db.flush()
    for i, (title, st, d) in enumerate([("Literature review", "done", -20), ("Generator for planted instances", "done", -6),
                                        ("Baseline: WalkSAT + CDCL", "in_progress", 10), ("Quantum-inspired solver", "planned", 40),
                                        ("Scaling experiments", "planned", 75), ("Report and talk", "planned", 110)]):
        db.add(Milestone(user_id=u.id, project_id=proj.id, title=title, status=st, position=i,
                         target_on=t + timedelta(days=d) if st != "done" else None, done_on=t + timedelta(days=d) if st == "done" else None))
    db.add(Experiment(user_id=u.id, project_id=proj.id, title="WalkSAT on n=200, α=4.2", status="running",
                      hypothesis="Runtime grows exponentially near α≈4.27"))
    for title, authors, year, st in [("The threshold for random k-SAT is 2^k log 2 − O(k)", "Achlioptas, Peres", 2004, "read"),
                                     ("Hiding solutions in random satisfiability problems", "Jia, Moore, Strain", 2005, "reading"),
                                     ("Quantum-inspired algorithms in practice", "Arrazola et al.", 2020, "to_read")]:
        p = Paper(user_id=u.id, title=title, authors=authors, year=year, status=st); db.add(p); db.flush()
        db.add(ProjectPaper(user_id=u.id, project_id=proj.id, paper_id=p.id))
    db.add(LogEntry(user_id=u.id, project_id=proj.id, occurred_on=t - timedelta(days=2), title="Supervisor meeting", type="meeting",
                    takeaways="Use planted instances with hidden solution; compare to CDCL.", next_actions="Implement generator tests; read Jia et al.",
                    status="done", reviewed=True))
    now = datetime.now(timezone.utc)
    for back, mins in [(13, 50), (11, 75), (10, 25), (8, 100), (7, 50), (5, 125), (4, 75), (3, 50), (2, 100), (1, 75)]:
        s = Session(user_id=u.id, course_id=ode.id, title="Sheet work", planned_on=t - timedelta(days=back), status="done",
                    rounds=2, rounds_done=2, focus_min=25)
        db.add(s); db.flush()
        st = now - timedelta(days=back, minutes=mins)
        db.add(Interval(user_id=u.id, session_id=s.id, kind="focus", started_at=st, ended_at=st + timedelta(minutes=mins), completed=True))
        db.add(LogEntry(user_id=u.id, course_id=ode.id, session_id=s.id, occurred_on=t - timedelta(days=back), title="Sheet work",
                        type="focus", minutes=mins, reviewed=True))
    for i, (title, ctx, goals) in enumerate([("Numerical ODEs — Sheet 3, ex. 1–2", ode, ["Solve ex. 1 (a)–(c)", "Check stability region numerically"]),
                                             ("Read Jia et al. 2005", proj, ["Summarise the planted model", "Note what to reuse"]),
                                             ("Parallel Systems — PBL 3 cache coherence", active["Parallel Systems"], ["MESI state diagram", "Write the report section"])]):
        s = Session(user_id=u.id, title=title, planned_on=t, position=i, status="planned", source="claude", focus_min=25 if i else 1,
                    break_min=5 if i else 1, rounds=2,
                    course_id=ctx.id if isinstance(ctx, Course) else None, project_id=ctx.id if isinstance(ctx, Project) else None)
        db.add(s); db.flush()
        for j, g in enumerate(goals):
            db.add(Goal(user_id=u.id, session_id=s.id, position=j, text=g))
    db.commit()
    print("demo data for", email)


if __name__ == "__main__":
    main(sys.argv[1])
