"""Planning sessions on the website, without Claude."""

import re
from datetime import date, timedelta

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Goal, Session, User
from app.services import lookup, records as R
from app.services import sessions as S


def token(c, path="/plan/sessions/new"):
    return re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).get_data(as_text=True)).group(1)


def add(c, **fields):
    data = {"title": "Sheet 4", "planned_on": date.today().isoformat(), "parent": "", "focus_min": "25", "break_min": "5",
            "rounds": "2", "new_goals": "Ex 1\nEx 2\n\n", **fields}
    return c.post("/plan/sessions/new", data={"csrf_token": token(c), **data})


def only_session(c):
    with SessionLocal() as s:
        return s.scalars(select(Session).where(Session.user_id == c.uid)).one()


def test_add_shows_everywhere_and_claude_sees_it(make_user):
    c = make_user()
    with SessionLocal() as s:
        [course] = R.save(s, s.get(User, c.uid), "course", [R.CourseIn(name="Numerical ODEs")])
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    r = add(c, parent=f"c:{course['id']}", planned_on=tomorrow, next="/plan#d-" + tomorrow)
    assert r.status_code == 302 and r.headers["Location"] == "/plan#d-" + tomorrow
    page = c.get("/plan").get_data(as_text=True)
    assert "Sheet 4" in page and "Numerical ODEs, 2 × 25 min, 0 of 2 goals" in page
    with SessionLocal() as s:
        seen = lookup.sessions_between(s, s.get(User, c.uid), date.fromisoformat(tomorrow), date.fromisoformat(tomorrow))
    [x] = seen["sessions"]
    assert x["source"] == "web" and [g["text"] for g in x["goals"]] == ["Ex 1", "Ex 2"] and x["context"] == "Numerical ODEs"


def test_edit_move_goals_and_skip(make_user):
    c = make_user()
    add(c)
    sess = only_session(c)
    with SessionLocal() as s:
        u = s.get(User, c.uid)
        goals = s.scalars(select(Goal).where(Goal.session_id == sess.id).order_by(Goal.position)).all()
        S.update_goal(s, u, goals[0].id, S.GoalPatch(done=True))           # ticked on the timer
        g1, g2 = str(goals[0].id), str(goals[1].id)
    path = f"/plan/sessions/{sess.id}/edit"
    form = c.get(path).get_data(as_text=True)
    assert "Ex 1" in form and "done" in form
    friday = (date.today() + timedelta(days=3)).isoformat()
    r = c.post(path, data={"csrf_token": token(c, path), "title": "Sheet 4 (rest)", "planned_on": friday, "parent": "",
                           "focus_min": "50", "break_min": "10", "rounds": "1", "goal_id": [g1, g2],
                           "goal_text": ["Ex 1 renamed", "Ex 2"], "goal_remove": [g2], "new_goals": "Ex 3",
                           "status": ["skipped", "planned"]})
    assert r.status_code == 302
    with SessionLocal() as s:
        x = S.get(s, s.get(User, c.uid), sess.id)
    assert x["title"] == "Sheet 4 (rest)" and x["planned_on"] == friday and x["focus_min"] == 50 and x["rounds"] == 1
    assert [(g["text"], g["done"]) for g in x["goals"]] == [("Ex 1 renamed", True), ("Ex 3", False)]
    assert x["status"] == "skipped"
    r = c.post(path, data={"csrf_token": token(c, path), "title": "Sheet 4 (rest)", "planned_on": friday, "focus_min": "50",
                           "break_min": "10", "rounds": "1", "goal_id": [g1], "goal_text": [""], "status": "planned"})
    with SessionLocal() as s:
        x = S.get(s, s.get(User, c.uid), sess.id)
    assert x["status"] == "planned" and [g["text"] for g in x["goals"]] == ["Ex 3"]        # emptied goal = removed


def test_errors_keep_input_and_change_nothing(make_user):
    a, b = make_user("a@uni.de"), make_user("b@uni.de")
    add(a, new_goals="A goal")
    add(b, title="B's", new_goals="B goal")
    sa, sb = only_session(a), only_session(b)
    with SessionLocal() as s:
        b_goal = str(s.scalar(select(Goal.id).where(Goal.session_id == sb.id)))
    path = f"/plan/sessions/{sa.id}/edit"
    r = a.post(path, data={"csrf_token": token(a, path), "title": "Renamed", "planned_on": date.today().isoformat(),
                           "focus_min": "25", "break_min": "5", "rounds": "2", "goal_id": [b_goal], "goal_text": ["stolen"]})
    assert r.status_code == 400 and "Renamed" in r.get_data(as_text=True)
    with SessionLocal() as s:
        assert s.get(Session, sa.id).title == "Sheet 4" and s.get(Goal, b_goal).text == "B goal"     # all or nothing
    r = add(a, title="", new_goals="keep this goal")
    assert r.status_code == 400 and "keep this goal" in r.get_data(as_text=True)
    r = add(a, focus_min="999")
    assert r.status_code == 400 and "Focus minutes" in r.get_data(as_text=True)
    add(a, title="Second", new_goals="Second goal")                     # a goal of my other session can't be moved in
    with SessionLocal() as s:
        mine = str(s.scalar(select(Goal.id).where(Goal.text == "Second goal")))
    r = a.post(path, data={"csrf_token": token(a, path), "title": "Sheet 4", "planned_on": date.today().isoformat(),
                           "focus_min": "25", "break_min": "5", "rounds": "2", "goal_id": [mine], "goal_text": ["moved"]})
    assert r.status_code == 400
    with SessionLocal() as s:
        assert s.get(Goal, mine).text == "Second goal"
    for p in (f"/plan/sessions/{sb.id}/edit", f"/plan/sessions/{sb.id}/delete"):
        assert a.get(p).status_code == 404
    assert a.post(f"/plan/sessions/{sb.id}/delete", data={"csrf_token": token(a)}).status_code == 404


def test_delete_and_safe_return(make_user):
    c = make_user()
    add(c)
    sid = only_session(c).id
    path = f"/plan/sessions/{sid}/delete"
    assert c.post(path).status_code == 400                                              # CSRF
    r = c.post(path, data={"csrf_token": token(c, path), "next": "https://evil.example/"})
    assert r.status_code == 302 and r.headers["Location"] == "/plan"
    with SessionLocal() as s:
        assert s.get(Session, sid) is None
    assert "Nothing planned for the next two weeks yet." in c.get("/plan").get_data(as_text=True)


def test_today_links_to_editing(make_user):
    c = make_user()
    html = c.get("/").get_data(as_text=True)
    assert 'id="editlink"' in html and "/plan" in html
