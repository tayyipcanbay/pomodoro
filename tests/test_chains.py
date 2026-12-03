"""Chains: what counts, periods in the user's timezone, streaks, and who can see what."""

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.db import SessionLocal
from app.models import Interval, Session, User
from app.services import chains as C
from app.services import records as R
from app.services.common import Invalid, today


def user(make_user, email="c@uni.de", tz="Europe/Berlin"):
    c = make_user(email)
    with SessionLocal() as s:
        s.execute(update(User).where(User.id == c.uid).values(timezone=tz))
        s.commit()
    return c


def log(s, u, day, minutes):
    R.save(s, u, "log_entry", [R.LogIn(title="work", occurred_on=day, minutes=minutes, type="exercise")])


def target(s, u, **kw):
    [t] = R.save(s, u, "target", [R.TargetIn(**kw)])
    return [x for x in C.chains(s, u) if x["id"] == t["id"]][0]


def test_weekly_active_days_streak(make_user):
    c = user(make_user)
    with SessionLocal() as s:
        u = s.get(User, c.uid)
        now = today(u)
        monday = now - timedelta(days=now.weekday())
        start = monday - timedelta(weeks=4)
        # 4 weeks ago: 3 days (met) · 3 weeks ago: 1 day (broken) · 2 and 1 weeks ago: 3 days each (met)
        for week, n in ((4, 3), (3, 1), (2, 3), (1, 3)):
            for d in range(n):
                log(s, u, monday - timedelta(weeks=week) + timedelta(days=d), 30)
        ch = target(s, u, kind="active_days", period="week", amount=3, starts_on=start)
    assert [l["met"] for l in ch["links"]] == [True, False, True, True, False]
    assert ch["links"][-1]["current"] and ch["streak"] == 2 and ch["best"] == 2      # this week is still open
    assert ch["title"] == "Study on 3 days a week" and ch["progress"].startswith("0 of 3 days")


def test_daily_focus_counts_timer_and_logs_once(make_user):
    c = user(make_user)
    with SessionLocal() as s:
        u = s.get(User, c.uid)
        now = today(u)
        sess = Session(user_id=u.id, title="x", planned_on=now, status="done",
                       finished_at=datetime.now(timezone.utc))
        s.add(sess); s.flush()
        start = datetime.now(timezone.utc) - timedelta(minutes=40)
        s.add(Interval(user_id=u.id, session_id=sess.id, kind="focus", started_at=start, ended_at=start + timedelta(minutes=30)))
        s.commit()
        R.save(s, u, "log_entry", [R.LogIn(title="timer", minutes=30, type="focus")])   # not linked: counts as extra
        log(s, u, now, 15)
        ch = target(s, u, kind="focus_minutes", period="day", amount=60, starts_on=now)
        sessions = target(s, u, kind="sessions_done", period="day", amount=1, starts_on=now)
    assert ch["links"][-1]["value"] == 75 and ch["met_now"] and ch["streak"] == 1
    assert sessions["met_now"] and sessions["title"] == "Finish 1 session a day"


def test_days_follow_the_users_timezone(make_user):
    c = user(make_user, tz="Asia/Tokyo")
    with SessionLocal() as s:
        u = s.get(User, c.uid)
        now = today(u)
        sess = Session(user_id=u.id, title="x", planned_on=now)
        s.add(sess); s.flush()
        # 30 minutes that started at 15:30 UTC yesterday = 00:30 today in Tokyo
        start = datetime.combine(now - timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=15, minutes=30)
        s.add(Interval(user_id=u.id, session_id=sess.id, kind="focus", started_at=start, ended_at=start + timedelta(minutes=30)))
        s.commit()
        days = C.daily(s, u, now - timedelta(days=1), now)
    assert days[now]["minutes"] == 30 and days[now - timedelta(days=1)]["minutes"] == 0


def test_rules_and_privacy(make_user):
    a, b = user(make_user, "a@uni.de"), user(make_user, "b@uni.de")
    with SessionLocal() as s:
        ua, ub = s.get(User, a.uid), s.get(User, b.uid)
        with pytest.raises(Invalid):
            R.save(s, ua, "target", [R.TargetIn(kind="active_days", period="day", amount=1)])
        with pytest.raises(Invalid):
            R.save(s, ua, "target", [R.TargetIn(kind="active_days", period="week", amount=8)])
        [t] = R.save(s, ua, "target", [R.TargetIn(kind="focus_minutes", period="week", amount=600)])
        log(s, ub, today(ub), 600)                                    # b's work doesn't help a's chain
        assert C.chains(s, ub) == []
        [ch] = C.chains(s, ua)
        assert ch["title"] == "Focus 10 hours a week" and ch["links"][-1]["value"] == 0
        assert t["starts_on"] == today(ua).isoformat()


# ---------- website ----------

import re  # noqa: E402

from app.models import Target  # noqa: E402
from sqlalchemy import select  # noqa: E402


def csrf(c, path):
    return re.search(r'name="csrf_token" value="([^"]+)"', c.get(path).get_data(as_text=True)).group(1)


def test_start_change_delete_chain_on_the_website(make_user):
    c = user(make_user)
    r = c.post("/log/chains/new", data={"csrf_token": csrf(c, "/log/chains/new"), "kind": "focus_minutes", "amount": "1.5",
                                        "unit": "hours", "period": "day"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/log#chains")
    log = c.get("/log").get_data(as_text=True)
    assert "Focus 90 minutes a day" in log and '<svg class="chain"' in log and "days in a row" in log
    with SessionLocal() as s:
        t = s.scalars(select(Target).where(Target.user_id == c.uid)).one()
    path = f"/log/chains/{t.id}/edit"
    assert 'value="90"' in c.get(path).get_data(as_text=True)          # under 2 hours: shown in minutes
    r = c.post(path, data={"csrf_token": csrf(c, path), "kind": "active_days", "amount": "5", "period": "day"})
    assert r.status_code == 302                                         # study days are always weekly
    with SessionLocal() as s:
        t2 = s.get(Target, t.id)
        assert (t2.kind, t2.period, t2.amount) == ("active_days", "week", 5)
    r = c.post(path, data={"csrf_token": csrf(c, path), "kind": "active_days", "amount": "9", "period": "week"})
    assert r.status_code == 400 and "at most 7" in r.get_data(as_text=True)
    dpath = f"/log/chains/{t.id}/delete"
    assert c.post(dpath).status_code == 400                             # CSRF
    assert c.post(dpath, data={"csrf_token": csrf(c, dpath)}).status_code == 302
    with SessionLocal() as s:
        assert s.get(Target, t.id) is None


def test_chains_belong_to_their_owner(make_user):
    a, b = user(make_user, "a@uni.de"), user(make_user, "b@uni.de")
    a.post("/log/chains/new", data={"csrf_token": csrf(a, "/log/chains/new"), "kind": "sessions_done", "amount": "2", "period": "week"})
    with SessionLocal() as s:
        tid = s.scalars(select(Target.id).where(Target.user_id == a.uid)).one()
    for p in (f"/log/chains/{tid}/edit", f"/log/chains/{tid}/delete"):
        assert b.get(p).status_code == 404
        assert b.post(p, data={"csrf_token": csrf(b, "/log/chains/new"), "kind": "sessions_done", "amount": "1"}).status_code == 404
    assert "Finish 2 sessions a week" not in b.get("/log").get_data(as_text=True)


def test_every_page_has_the_header_timer(make_user):
    c = user(make_user)
    for path in ("/", "/study", "/log", "/notes"):
        html = c.get(path).get_data(as_text=True)
        assert 'id="mini"' in html and 'id="hprogress"' in html and "/static/sound.js" in html
