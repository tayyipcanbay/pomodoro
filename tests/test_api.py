"""Sessions API: login, CSRF, ownership, validation, real focus minutes."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Course, Interval, LogEntry, LogTopic, Session, Topic
from tests.conftest import call


def iso(dt):
    return dt.isoformat()


@pytest.fixture
def me(make_user):
    return make_user("me@uni.de")


@pytest.fixture
def other(make_user):
    return make_user("other@uni.de")


def new_session(c, **kw):
    body = {"title": "Sheet 3", "goals": ["ex 1", "ex 2"], **kw}
    r = call(c, "POST", "/api/sessions", body)
    assert r.status_code == 201, r.json
    return r.json


# ---------- access ----------

@pytest.mark.parametrize("method,path", [
    ("GET", "/api/today"), ("POST", "/api/sessions"), ("GET", "/api/sessions/x"), ("PATCH", "/api/sessions/x"),
    ("DELETE", "/api/sessions/x"), ("POST", "/api/sessions/x/finish"), ("POST", "/api/sessions/x/goals"),
    ("PATCH", "/api/goals/x"), ("POST", "/api/sessions/x/intervals"), ("GET", "/api/options"), ("PATCH", "/api/me"),
])
def test_api_needs_login(client, method, path):
    r = client.open(path, method=method, json={})
    assert r.status_code in (400, 401)          # 400 = CSRF refused first for writes, 401 for reads
    if method == "GET":
        assert r.status_code == 401 and r.json == {"error": "login required"}


def test_writes_need_csrf(me):
    r = call(me, "POST", "/api/sessions", {"title": "x"}, csrf=False)
    assert r.status_code == 400 and "security token" in r.json["error"]
    s = new_session(me)
    assert call(me, "PATCH", f"/api/sessions/{s['id']}", {"notes": "x"}, csrf=False).status_code == 400
    assert call(me, "DELETE", f"/api/sessions/{s['id']}", csrf=False).status_code == 400


def test_other_user_cannot_touch_my_session(me, other):
    s = new_session(me)
    gid = s["goals"][0]["id"]
    assert call(other, "GET", f"/api/sessions/{s['id']}").status_code == 404
    assert call(other, "PATCH", f"/api/sessions/{s['id']}", {"notes": "pwned"}).status_code == 404
    assert call(other, "POST", f"/api/sessions/{s['id']}/finish").status_code == 404
    assert call(other, "DELETE", f"/api/sessions/{s['id']}").status_code == 404
    assert call(other, "PATCH", f"/api/goals/{gid}", {"done": True}).status_code == 404
    assert call(other, "POST", f"/api/sessions/{s['id']}/goals", {"text": "x"}).status_code == 404
    now = datetime.now(timezone.utc)
    r = call(other, "POST", f"/api/sessions/{s['id']}/intervals",
             {"kind": "focus", "started_at": iso(now - timedelta(minutes=5)), "ended_at": iso(now)})
    assert r.status_code == 404
    assert call(other, "GET", "/api/today").json["sessions"] == []
    assert call(me, "GET", f"/api/sessions/{s['id']}").json["notes"] == ""


def test_cannot_attach_someone_elses_course(me, other):
    with SessionLocal() as db:
        c = Course(user_id=other.uid, name="Their course"); db.add(c); db.commit(); cid = str(c.id)
    r = call(me, "POST", "/api/sessions", {"title": "x", "course_id": cid})
    assert r.status_code == 404


# ---------- validation ----------

@pytest.mark.parametrize("body", [
    {}, {"title": ""}, {"title": "x", "focus_min": 0}, {"title": "x", "rounds": 21}, {"title": "x", "extra": 1},
    {"title": "x" * 301}, {"title": "x", "goals": ["y" * 501]}, {"title": "x", "goals": ["g"] * 21},
    {"title": "x", "course_id": "not-a-uuid"},
])
def test_bad_session_input(me, body):
    assert call(me, "POST", "/api/sessions", body).status_code == 422


def test_course_and_project_together_refused(me):
    from app.models import Project
    with SessionLocal() as db:
        c, p = Course(user_id=me.uid, name="c"), Project(user_id=me.uid, title="p")
        db.add_all([c, p]); db.commit(); cid, pid = str(c.id), str(p.id)
    assert call(me, "POST", "/api/sessions", {"title": "x", "course_id": cid, "project_id": pid}).status_code == 400


@pytest.mark.parametrize("delta_start,delta_end,code", [
    (timedelta(minutes=-5), timedelta(minutes=-10), 400),     # ends before it starts
    (timedelta(hours=-5), timedelta(0), 400),                 # longer than 4 hours
    (timedelta(days=-3), timedelta(days=-3, minutes=20), 400),  # too old
    (timedelta(minutes=10), timedelta(minutes=30), 400),      # in the future
])
def test_bad_intervals(me, delta_start, delta_end, code):
    s = new_session(me)
    now = datetime.now(timezone.utc)
    r = call(me, "POST", f"/api/sessions/{s['id']}/intervals",
             {"kind": "focus", "started_at": iso(now + delta_start), "ended_at": iso(now + delta_end)})
    assert r.status_code == code


def test_naive_times_refused(me):
    s = new_session(me)
    r = call(me, "POST", f"/api/sessions/{s['id']}/intervals",
             {"kind": "focus", "started_at": "2026-11-23T10:00:00", "ended_at": "2026-11-23T10:20:00"})
    assert r.status_code == 400


def test_bad_json_body(me):
    r = me.post("/api/sessions", data="[1,2]", content_type="application/json", headers={"X-CSRFToken": me.csrf})
    assert r.status_code == 400


# ---------- the flow ----------

def test_full_session_flow_writes_log_with_real_minutes(me):
    with SessionLocal() as db:
        c = Course(user_id=me.uid, name="Numerical ODEs"); db.add(c); db.flush()
        t = Topic(user_id=me.uid, course_id=c.id, name="RK stability"); db.add(t); db.commit()
        cid, tid = str(c.id), str(t.id)
    s = new_session(me, course_id=cid, topic_ids=[tid], focus_min=25, rounds=2)
    assert s["context"] == "Numerical ODEs" and s["topics"][0]["name"] == "RK stability"
    assert [g["text"] for g in s["goals"]] == ["ex 1", "ex 2"]

    now = datetime.now(timezone.utc)
    # two focus stretches (paused once) and a break
    for a, b, kind in ((-60, -45, "focus"), (-44, -34, "focus"), (-34, -29, "break")):
        r = call(me, "POST", f"/api/sessions/{s['id']}/intervals",
                 {"kind": kind, "started_at": iso(now + timedelta(minutes=a)), "ended_at": iso(now + timedelta(minutes=b)),
                  "completed": b == -34})
        assert r.status_code == 201
    assert r.json["status"] == "active" and r.json["focused_minutes"] == 25

    g1, g2 = s["goals"]
    call(me, "PATCH", f"/api/goals/{g1['id']}", {"done": True})
    r = call(me, "PATCH", f"/api/goals/{g2['id']}", {"stuck": True})
    assert [(g["done"], g["stuck"]) for g in r.json["goals"]] == [(True, False), (False, True)]
    call(me, "PATCH", f"/api/sessions/{s['id']}", {"notes": "stiffness unclear", "rounds_done": 1})
    r = call(me, "POST", f"/api/sessions/{s['id']}/finish")
    assert r.json["status"] == "done"

    with SessionLocal() as db:
        e = db.scalar(select(LogEntry).where(LogEntry.session_id == s["id"]))
        assert e.minutes == 25 and e.type == "focus" and str(e.course_id) == cid
        assert e.takeaways == "stiffness unclear" and "✓ ex 1" in e.body and "⚠ ex 2" in e.body
        assert [str(x.topic_id) for x in db.scalars(select(LogTopic).where(LogTopic.log_id == e.id))] == [tid]

    # reopen and finish again: still one log entry, updated
    call(me, "PATCH", f"/api/sessions/{s['id']}", {"status": "active"})
    call(me, "POST", f"/api/sessions/{s['id']}/finish")
    with SessionLocal() as db:
        assert len(db.scalars(select(LogEntry).where(LogEntry.session_id == s["id"])).all()) == 1


def test_rounds_done_capped(me):
    s = new_session(me, rounds=2)
    assert call(me, "PATCH", f"/api/sessions/{s['id']}", {"rounds_done": 5}).json["rounds_done"] == 2


def test_today_includes_leftovers_but_not_old(me):
    today = date.today()
    new_session(me, title="today")
    new_session(me, title="3 days ago", planned_on=(today - timedelta(days=3)).isoformat())
    old = new_session(me, title="9 days ago", planned_on=(today - timedelta(days=9)).isoformat())
    done = new_session(me, title="done 2 days ago", planned_on=(today - timedelta(days=2)).isoformat())
    call(me, "POST", f"/api/sessions/{done['id']}/finish")
    titles = [s["title"] for s in call(me, "GET", "/api/today").json["sessions"]]
    assert "today" in titles and "3 days ago" in titles
    assert "9 days ago" not in titles and "done 2 days ago" not in titles


def test_delete_session_keeps_log(me):
    s = new_session(me)
    call(me, "POST", f"/api/sessions/{s['id']}/finish")
    assert call(me, "DELETE", f"/api/sessions/{s['id']}").status_code == 200
    with SessionLocal() as db:
        assert db.get(Session, s["id"]) is None
        assert len(db.scalars(select(LogEntry).where(LogEntry.user_id == me.uid)).all()) == 1


def test_goal_limit(me):
    s = new_session(me, goals=["g"] * 20)
    assert call(me, "POST", f"/api/sessions/{s['id']}/goals", {"text": "one more"}).status_code == 400


def test_timezone_update(me):
    assert call(me, "PATCH", "/api/me", {"timezone": "Asia/Tokyo"}).json == {"timezone": "Asia/Tokyo"}
    assert call(me, "PATCH", "/api/me", {"timezone": "Mars/Base"}).status_code == 400
    assert call(me, "GET", "/api/today").json["timezone"] == "Asia/Tokyo"


def test_options_only_mine(me, other):
    with SessionLocal() as db:
        db.add_all([Course(user_id=me.uid, name="Mine", status="active"), Course(user_id=other.uid, name="Theirs", status="active")])
        db.commit()
    assert [c["name"] for c in call(me, "GET", "/api/options").json["courses"]] == ["Mine"]


# ---------- drag-and-drop reorder ----------

def test_reorder_moves_and_orders_sessions(me):
    today = date.today().isoformat()
    other_day = (date.today() + timedelta(days=2)).isoformat()
    a = new_session(me, title="First", planned_on=today)
    b = new_session(me, title="Second", planned_on=today)
    # Move "Second" to another day; it should land there at position 0.
    r = call(me, "POST", "/api/sessions/reorder", {"planned_on": other_day, "ids": [b["id"]]})
    assert r.status_code == 200 and r.json == {"ok": True}
    with SessionLocal() as s:
        moved = s.get(Session, b["id"])
        assert moved.planned_on.isoformat() == other_day and moved.position == 0
    # Reorder within today: put First at index 1.
    r = call(me, "POST", "/api/sessions/reorder", {"planned_on": today, "ids": [b["id"], a["id"]]})
    assert r.status_code == 200
    with SessionLocal() as s:
        first = s.get(Session, a["id"])
        second = s.get(Session, b["id"])
        assert first.planned_on.isoformat() == today and first.position == 1
        assert second.planned_on.isoformat() == today and second.position == 0


def test_reorder_ignores_other_users_sessions(me, other):
    mine = new_session(me, title="Mine")
    theirs = new_session(other, title="Theirs")
    day = (date.today() + timedelta(days=3)).isoformat()
    r = call(me, "POST", "/api/sessions/reorder", {"planned_on": day, "ids": [mine["id"], theirs["id"]]})
    assert r.status_code == 200
    with SessionLocal() as s:
        assert s.get(Session, mine["id"]).planned_on.isoformat() == day
        assert s.get(Session, theirs["id"]).planned_on.isoformat() != day   # untouched


def test_open_ended_session_roundtrip(me):
    s = new_session(me, title="Deep work", open_ended=True, rounds=1)
    assert s["open_ended"] is True
    # toggling it off via PATCH
    r = call(me, "PATCH", "/api/sessions/" + s["id"], {"open_ended": False})
    assert r.status_code == 200 and r.json["open_ended"] is False


def test_day_focus_breakdown(me):
    s = new_session(me, title="ODE sheet")
    start = datetime.now(timezone.utc) - timedelta(minutes=30)
    end = start + timedelta(minutes=25)
    r = call(me, "POST", f"/api/sessions/{s['id']}/intervals",
             {"kind": "focus", "started_at": iso(start), "ended_at": iso(end)})
    assert r.status_code in (200, 201)
    today = date.today().isoformat()
    r = call(me, "GET", f"/api/day-focus?date={today}")
    assert r.status_code == 200
    body = r.json
    assert body["date"] == today and body["total"] >= 20
    titles = [x["title"] for g in body["groups"] for x in g["sessions"]]
    assert "ODE sheet" in titles


def test_day_focus_bad_date(me):
    r = call(me, "GET", "/api/day-focus?date=notadate")
    assert r.status_code == 400
