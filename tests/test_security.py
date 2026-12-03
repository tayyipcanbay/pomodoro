"""Attacks a logged-in (but not admin) friend could try. Each must fail."""
import re
import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Invite, User
from tests.conftest import call, csrf_from


@pytest.fixture
def me(make_user):
    return make_user("me@uni.de")


def test_admin_actions_refused_for_normal_users(me):
    page = me.get("/settings").get_data(as_text=True)
    token = csrf_from(page)
    assert me.post("/admin/invites", data={"csrf_token": token, "plan": "plus"}).status_code in (403, 404)
    assert me.post(f"/admin/users/{me.uid}/plan", data={"csrf_token": token, "plan": "plus"}).status_code in (403, 404)
    with SessionLocal() as db:
        assert db.scalar(select(Invite)) is None
        assert db.get(User, me.uid).plan == "basic"


def test_api_writes_need_the_csrf_header(me):
    for method, path, body in (("POST", "/api/sessions", {"title": "x"}), ("PATCH", "/api/me", {"timezone": "UTC"})):
        r = me.open(path, method=method, json=body)                       # no X-CSRFToken
        assert r.status_code == 400, path


def test_no_mass_assignment(me):
    """Fields a user must not set are not accepted, whatever the request carries."""
    r = call(me, "POST", "/api/sessions", {"title": "x", "user_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code in (400, 422)
    r = call(me, "PATCH", "/api/me", {"timezone": "UTC", "plan": "plus"})
    assert r.status_code in (400, 422)
    with SessionLocal() as db:
        assert db.get(User, me.uid).plan == "basic"


@pytest.mark.parametrize("tz", ["../../../etc/passwd", "/etc/passwd", "Europe/../../etc/passwd", "Not/AZone", ""])
def test_timezones_are_from_a_fixed_list(me, tz):
    assert call(me, "PATCH", "/api/me", {"timezone": tz}).status_code in (400, 422)
    from app.services import records as R
    with SessionLocal() as db:
        with pytest.raises(R.Invalid):
            R.save_profile(db, db.get(User, me.uid), R.ProfileIn(timezone=tz))


def test_export_is_a_download_not_a_page(me):
    r = me.get("/settings/export")
    assert r.mimetype == "application/json" and "attachment" in r.headers.get("Content-Disposition", "")
    assert r.headers.get("X-Content-Type-Options") == "nosniff"


def test_maths_per_note_is_capped():
    from app.render import MAX_FORMULAS, markdown
    out = str(markdown("$x$ " * (MAX_FORMULAS + 50)))
    assert out.count("<math") == MAX_FORMULAS and out.count("math-error") == 0 and out.count("$x$") == 50


def test_pages_are_isolated_from_other_windows(me):
    r = me.get("/")
    assert r.headers.get("Cross-Origin-Opener-Policy") == "same-origin" and r.headers.get("X-Frame-Options") == "DENY"


def test_sign_out_on_every_device(make_user):
    from app.db import SessionLocal
    from app.models import User
    laptop = make_user("roam@uni.de")
    phone = laptop.application.test_client()
    phone.set_cookie("pomodoro", laptop.get_cookie("pomodoro").value)       # the same account in another browser
    assert phone.get("/settings").status_code == 200
    page = laptop.get("/settings").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    r = laptop.post("/settings/sign-out-everywhere", data={"csrf_token": token})
    assert r.status_code == 302 and "signed_out" in r.headers["Location"]
    assert phone.get("/settings").status_code == 302 and laptop.get("/settings").status_code == 302
    with SessionLocal() as s:
        assert s.query(User).filter_by(email="roam@uni.de").one().session_epoch == 1


def test_rate_limits_count_an_ipv6_network_as_one_visitor(app):
    from app.auth import client_key
    with app.test_request_context(environ_base={"REMOTE_ADDR": "2001:db8:1:2:aaaa::1"}):
        a = client_key()
    with app.test_request_context(environ_base={"REMOTE_ADDR": "2001:db8:1:2:ffff::9"}):
        b = client_key()
    with app.test_request_context(environ_base={"REMOTE_ADDR": "203.0.113.7"}):
        assert client_key() == "203.0.113.7"
    assert a == b == "2001:db8:1:2::/64"


def test_every_page_refuses_other_host_names(client):
    """Including pages that never build an absolute URL themselves (Flask only checks Host when it's read)."""
    for path in ("/", "/login", "/healthz", "/static/app.css", "/guide"):
        assert client.get(path, headers={"Host": "evil.example"}).status_code == 400, path
