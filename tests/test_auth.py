"""Sign-in, invites and sessions."""
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text

from app import create_app, invites
from app.db import SessionLocal
from app.models import Invite, User
from tests.conftest import csrf_from, google_user, sign_in


def make_invite(days=14, note="test"):
    with SessionLocal() as s:
        code, inv = invites.create(s, note, days, None)
        s.commit()
        return code, inv.id


def users():
    with SessionLocal() as s:
        return s.scalars(select(User)).all()


def join(client, code):
    page = client.get("/join")
    return client.post("/join", data={"code": code, "csrf_token": csrf_from(page.get_data(as_text=True))})


# ---------- basics ----------

def test_health_and_headers(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json == {"ok": True}
    csp = r.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "form-action 'self'" in csp
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_home_needs_login(client):
    # logged out, "/" is the public landing page; the app pages still require login
    home = client.get("/")
    assert home.status_code == 200 and b"Sign in with Google" in home.data and b"Up next" not in home.data
    assert b"Request access" not in home.data                     # no REQUEST_EMAIL set: no button, no email in the code
    assert client.get("/study").status_code == 302 and client.get("/study").headers["Location"].startswith("/login")


def test_request_access_button_uses_the_configured_email(monkeypatch):
    monkeypatch.setenv("REQUEST_EMAIL", "hello@example.org")
    html = create_app().test_client().get("/").get_data(as_text=True)
    assert 'href="mailto:hello@example.org?subject=Pomodoro%20early%20access"' in html


def test_login_page_and_google_redirect(client, google):
    assert b"Continue with Google" in client.get("/login").data
    r = client.get("/auth/google")
    assert r.status_code == 302 and r.headers["Location"].startswith("https://accounts.google.com/")
    assert google.redirect_uri == "http://localhost/auth/google/callback"


def test_callback_uses_https_behind_proxy(client, google):
    client.get("/auth/google", headers={"X-Forwarded-Proto": "https"})
    assert google.redirect_uri == "https://localhost/auth/google/callback"


# ---------- Google results ----------

@pytest.mark.parametrize("info", [
    google_user(verified=False),
    {"userinfo": {"sub": "g-1", "email": "", "email_verified": True}},
    {"userinfo": {"email": "a@b.de", "email_verified": True}},
    {"userinfo": {"sub": "g-1", "email": "a@b.de", "email_verified": "true"}},   # must be a real boolean
    {},
])
def test_bad_google_identity_refused(client, google, info):
    google.next = info
    r = client.get("/auth/google/callback")
    assert r.status_code == 302 and "error=" in r.headers["Location"]
    assert users() == []


def test_google_failure_handled(client, google):
    google.next = RuntimeError("state mismatch")
    r = client.get("/auth/google/callback")
    assert r.status_code == 302 and "error=failed" in r.headers["Location"]


def test_admin_email_signs_up_without_invite(client, google):
    r = sign_in(client, google, sub="g-admin", email="admin@example.com", name="Tayyip")
    assert r.status_code == 302 and r.headers["Location"] == "/"
    [u] = users()
    assert u.is_admin and u.email == "admin@example.com"
    home = client.get("/")
    assert home.status_code == 200 and b"Up next" in home.data and b"Admin" in home.data


def test_stranger_needs_invite(client, google):
    r = sign_in(client, google)
    assert r.headers["Location"] == "/join"
    assert users() == []                                   # nothing created yet
    assert b"Up next" not in client.get("/").data          # not signed in: landing, not the app


# ---------- invites ----------

def test_valid_invite_creates_account(client, google):
    code, inv_id = make_invite()
    sign_in(client, google)
    r = join(client, code.lower().replace("-", " "))       # forgiving about case and separators
    assert r.status_code == 302 and r.headers["Location"] == "/"
    [u] = users()
    assert u.email == "friend@uni.de" and not u.is_admin
    with SessionLocal() as s:
        inv = s.get(Invite, inv_id)
        assert inv.used_by == u.id and inv.used_at is not None
    assert client.get("/").status_code == 200


def test_invite_is_single_use(client, app, google):
    code, _ = make_invite()
    sign_in(client, google)
    join(client, code)
    other = app.test_client()
    sign_in(other, google, sub="g-2", email="second@uni.de")
    r = join(other, code)
    assert r.status_code == 400 and b"already used" in r.data
    assert len(users()) == 1


def test_expired_invite_refused(client, google):
    code, inv_id = make_invite()
    with SessionLocal() as s:
        s.get(Invite, inv_id).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        s.commit()
    sign_in(client, google)
    assert join(client, code).status_code == 400
    assert users() == []


@pytest.mark.parametrize("code", ["", "nope", "AAAA-AAAA-AAAA-AAAA", "x" * 5000])
def test_wrong_codes_refused(client, google, code):
    make_invite()
    sign_in(client, google)
    assert join(client, code).status_code in (400, 413)
    assert users() == []


def test_only_hash_is_stored(client):
    code, inv_id = make_invite()
    with SessionLocal() as s:
        row = s.execute(text("SELECT * FROM invites")).mappings().one()
    assert invites.normalize(code) not in str(dict(row))
    assert row["code_hash"] == invites.hash_code(code)


def test_concurrent_redeem_only_one_wins(app):
    code, _ = make_invite()
    results, barrier = [], threading.Barrier(5)

    def go():
        with SessionLocal() as s:
            barrier.wait()
            results.append(invites.redeem(s, code))
            s.commit()
    threads = [threading.Thread(target=go) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(r is not None for r in results) == 1


def test_rate_limit_on_codes(client, google):
    sign_in(client, google)
    for _ in range(10):
        assert join(client, "WRONG-CODE-XXXX-XXXX").status_code == 400
    code, _ = make_invite()
    r = join(client, code)                                  # even a good code waits now
    assert r.status_code == 429 and users() == []


def test_join_without_google_step(client):
    r = client.get("/join")
    assert r.status_code == 302 and "error=expired" in r.headers["Location"]


def test_pending_identity_expires(client, google, monkeypatch):
    code, _ = make_invite()
    sign_in(client, google)
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 16 * 60)
    r = client.get("/join")
    assert r.status_code == 302 and "error=expired" in r.headers["Location"]


def test_join_post_needs_csrf(client, google):
    code, _ = make_invite()
    sign_in(client, google)
    r = client.post("/join", data={"code": code})
    assert r.status_code == 400 and users() == []


def test_same_google_account_twice_does_not_burn_second_invite(client, app, google):
    code1, _ = make_invite()
    code2, inv2 = make_invite()
    a, b = app.test_client(), app.test_client()
    sign_in(a, google)
    sign_in(b, google)                                       # same Google account, two tabs
    join(a, code1)
    r = join(b, code2)
    assert r.status_code == 302
    with SessionLocal() as s:
        assert s.get(Invite, inv2).used_at is None           # rolled back
    assert len(users()) == 1


# ---------- sessions ----------

def test_returning_user_skips_invite_and_updates_email(client, app, google):
    code, _ = make_invite()
    sign_in(client, google)
    join(client, code)
    fresh = app.test_client()
    r = sign_in(fresh, google, email="new@uni.de")
    assert r.headers["Location"] == "/"
    [u] = users()
    assert u.email == "new@uni.de"


def test_logout_is_post_only_and_clears_session(client, google):
    sign_in(client, google, email="admin@example.com", sub="g-admin")
    assert client.get("/logout").status_code == 405
    page = client.get("/").get_data(as_text=True)
    r = client.post("/logout", data={"csrf_token": csrf_from(page)})
    assert r.status_code == 302
    assert b"Up next" not in client.get("/").data          # logged out → landing


def test_logout_needs_csrf(client, google):
    sign_in(client, google, email="admin@example.com", sub="g-admin")
    assert client.post("/logout").status_code == 400
    assert client.get("/").status_code == 200


def test_session_epoch_logs_out_everywhere(client, google):
    sign_in(client, google, email="admin@example.com", sub="g-admin")
    with SessionLocal() as s:
        s.execute(text("UPDATE users SET session_epoch = session_epoch + 1"))
        s.commit()
    assert b"Up next" not in client.get("/").data          # session invalidated → landing, not the app
    assert client.get("/study").status_code == 302


def test_forged_session_cookie_rejected(app, client):
    client.set_cookie("pomodoro", "eyJ1aWQiOiIxMjMifQ.forged.sig")
    r = client.get("/")                                    # forged cookie ignored → public landing, no app content
    assert r.status_code == 200 and b"Up next" not in r.data
    assert client.get("/study").status_code == 302


@pytest.mark.parametrize("nxt,expected", [
    ("/admin/invites", "/admin/invites"),
    ("//evil.com", "/"),
    ("https://evil.com", "/"),
    ("/\\evil.com", "/"),
])
def test_next_redirect_is_same_site_only(client, google, nxt, expected):
    client.get("/login", query_string={"next": nxt})
    r = sign_in(client, google, email="admin@example.com", sub="g-admin")
    assert r.headers["Location"] == expected


def test_session_fixation_old_values_dropped(client, google):
    with client.session_transaction() as s:
        s["planted"] = "x"
    sign_in(client, google, email="admin@example.com", sub="g-admin")
    with client.session_transaction() as s:
        assert "planted" not in s and "uid" in s


# ---------- admin ----------

def test_admin_page_hidden_from_others(client, app, google):
    code, _ = make_invite()
    sign_in(client, google)
    join(client, code)
    assert client.get("/admin/invites").status_code == 404
    anon = app.test_client()
    assert anon.get("/admin/invites").status_code == 302


def test_admin_creates_invite_shown_once(client, google):
    sign_in(client, google, email="admin@example.com", sub="g-admin")
    page = client.get("/admin/invites").get_data(as_text=True)
    r = client.post("/admin/invites", data={"note": "Ali <script>", "days": "999", "csrf_token": csrf_from(page)})
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "Copy it now" in html
    assert "Ali &lt;script&gt;" in html and "<script>" not in html     # escaped
    assert r.headers["Cache-Control"] == "no-store"
    with SessionLocal() as s:
        inv = s.scalars(select(Invite)).one()
        assert inv.expires_at - datetime.now(timezone.utc) < timedelta(days=61)   # capped at 60
    again = client.get("/admin/invites").get_data(as_text=True)
    assert "Copy it now" not in again


def test_new_invite_code_works_end_to_end(client, app, google):
    sign_in(client, google, email="admin@example.com", sub="g-admin")
    page = client.get("/admin/invites").get_data(as_text=True)
    html = client.post("/admin/invites", data={"note": "Ali", "days": "7", "csrf_token": csrf_from(page)}).get_data(as_text=True)
    import re
    code = re.search(r'<output class="code big">([A-Z0-9-]+)</output>', html).group(1)
    friend = app.test_client()
    sign_in(friend, google, sub="g-ali", email="ali@uni.de")
    assert join(friend, code).headers["Location"] == "/"


# ---------- config ----------

@pytest.mark.parametrize("override", [{"SECRET_KEY": ""}, {"SECRET_KEY": "short"}, {"GOOGLE_CLIENT_ID": ""}, {"DATABASE_URL": ""}])
def test_refuses_to_start_misconfigured(override):
    with pytest.raises(RuntimeError):
        create_app(override)


def test_production_cookie_settings(monkeypatch):
    monkeypatch.setenv("SECURE_COOKIES", "1")
    with pytest.raises(RuntimeError):
        create_app()                                   # production needs an https PUBLIC_URL
    monkeypatch.setenv("PUBLIC_URL", "https://pomodoro.example.com/")
    app = create_app()
    assert app.config["PUBLIC_URL"] == "https://pomodoro.example.com"
    assert app.config["SESSION_COOKIE_NAME"] == "__Host-pomodoro"
    assert app.config["SESSION_COOKIE_SECURE"] and app.config["SESSION_COOKIE_HTTPONLY"]
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    r = app.test_client().get("/healthz")
    assert "max-age" in r.headers["Strict-Transport-Security"]


def test_db_url_normalized():
    from app.db import normalize_url
    assert normalize_url("postgresql://u:p@h/db?sslmode=require").startswith("postgresql+psycopg://")
    assert normalize_url("postgres://u:p@h/db").startswith("postgresql+psycopg://")
    assert normalize_url('"postgresql://u:p@h/db?sslmode=require"') == "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert normalize_url(" 'postgresql://u:p@h/db' ") == "postgresql+psycopg://u:p@h/db"
    with pytest.raises(RuntimeError) as e:
        normalize_url("mysql://u:secretpw@h/db")
    assert "secretpw" not in str(e.value)


def test_limiter_forgets_old_keys(monkeypatch):
    from app.auth import Limiter
    lim = Limiter(limit=2, window=60)
    real = time.time
    for i in range(5001):
        lim.hit(f"ip:{i}")
    monkeypatch.setattr(time, "time", lambda: real() + 120)
    lim.hit("ip:new")
    assert len(lim.hits) == 1 and not lim.blocked("ip:0")


def test_https_forms_need_same_origin_referer(make_user):
    """Over https Flask-WTF requires a same-origin Referer, so the policy must let browsers send it to us."""
    c = make_user()
    assert c.get("/settings").headers["Referrer-Policy"] == "same-origin"
    form = {"csrf_token": c.csrf, "timezone": "Europe/Berlin", "grade_scale": "de_1_5"}
    ok = c.post("/settings", data=form, base_url="https://localhost", headers={"Referer": "https://localhost/settings"})
    assert ok.status_code == 302
    for ref in (None, "https://evil.example/x"):
        bad = c.post("/settings", data=form, base_url="https://localhost", headers={"Referer": ref} if ref else {})
        assert bad.status_code == 400


def test_next_never_leaves_the_site():
    """Browsers strip tabs/newlines and treat \\ as /, so these would all end up on another site."""
    from app.auth import safe_next
    for bad in ("//evil.com", "/\\evil.com", "/\t/evil.com", "/\n/evil.com", "/\r/evil.com", "/\x00/evil.com", "/x\\..\\\\evil.com",
                "https://evil.com", "http:/evil.com", "javascript:alert(1)", "\\\\evil.com", " //evil.com", "///evil.com",
                "data:text/html,x", "/" + "a" * 2048, "", None):
        assert safe_next(bad) is None, repr(bad)
    for good in ("/", "/notes?x=1", "/study/courses/abc#t-1", "/.//x", "/%2F/x"):
        assert safe_next(good) == good, good


def test_login_next_with_a_tab_stays_home(client):
    r = client.get("/login?next=/%09/evil.com")
    assert r.status_code == 200
    with client.session_transaction() as s:
        assert "evil" not in str(s.get("next", ""))


# ---------- local development sign-in ----------

def dev_app(monkeypatch, **env):
    base = {"DEV_LOGIN": "1", "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "", "PUBLIC_URL": "http://localhost:8080",
            "SECURE_COOKIES": "0", "PROXY_HOPS": "0"}
    for k, v in {**base, **env}.items():
        monkeypatch.setenv(k, v)
    return create_app()


@pytest.mark.parametrize("env", [
    {"PUBLIC_URL": "https://pomodoro.example.com", "SECURE_COOKIES": "1"},     # a real site
    {"PUBLIC_URL": "http://pomodoro.example.com"},                              # reachable by others over http
    {"PUBLIC_URL": "http://192.168.1.10:8080"},
    {"SECURE_COOKIES": "1", "PUBLIC_URL": "http://localhost:8080"},
    {"PROXY_HOPS": "1"},                                                        # the visitor's address could be faked
])
def test_dev_login_refuses_anything_but_localhost(monkeypatch, env):
    with pytest.raises(RuntimeError, match="DEV_LOGIN"):
        dev_app(monkeypatch, **env)


def test_google_or_dev_login_is_required(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")
    with pytest.raises(RuntimeError, match="GOOGLE_CLIENT_ID"):
        create_app()


def test_dev_login_off_means_no_route(client):
    assert client.get("/auth/dev").status_code == 404
    assert client.post("/auth/dev", data={"email": "x@y.z"}).status_code in (400, 404)   # CSRF or 404, never a login


def test_dev_login_signs_in_and_admins_get_admin(monkeypatch):
    app = dev_app(monkeypatch, ADMIN_EMAILS="boss@example.com")
    from sqlalchemy import text as sql
    from app import db as dbmod
    with dbmod.engine.begin() as c:
        c.execute(sql("TRUNCATE invites, users, oauth_clients CASCADE"))
    c = app.test_client()
    assert c.get("/auth/google").headers["Location"] == "/auth/dev"          # no Google set up: go to dev sign-in
    page = c.get("/auth/dev").get_data(as_text=True)
    assert "Dev sign-in" in page
    r = c.post("/auth/dev", data={"email": "Boss@Example.com", "csrf_token": csrf_from(page)})
    assert r.status_code == 302
    with SessionLocal() as s:
        u = s.scalar(select(User).where(User.email == "boss@example.com"))
        assert u.is_admin and u.google_sub == "dev:boss@example.com"
    assert c.get("/admin/invites").status_code == 200
    assert c.post("/auth/dev", data={"email": "not an email", "csrf_token": csrf_from(page)}).status_code == 400


def test_proxy_hops_is_bounded(monkeypatch):
    monkeypatch.setenv("PROXY_HOPS", "9")
    with pytest.raises(RuntimeError, match="PROXY_HOPS"):
        create_app()


@pytest.mark.parametrize("private, cases", [
    ("0", (("127.0.0.1", True), ("::1", True), ("::ffff:127.0.0.1", True), ("172.17.0.1", False),
           ("10.0.0.5", False), ("203.0.113.66", False))),
    ("1", (("127.0.0.1", True), ("172.17.0.1", True), ("192.168.1.20", True), ("::ffff:10.1.2.3", True),
           ("203.0.113.66", False), ("2001:db8::1", False), ("::ffff:203.0.113.66", False))),
])
def test_dev_login_only_for_visitors_on_this_computer(monkeypatch, private, cases):
    """A server started with its port open: strangers must not be able to sign in. Private networks only by
    opt-in, since Docker Desktop, rootless port forwarding and some load balancers make internet visitors look
    private."""
    app = dev_app(monkeypatch, ADMIN_EMAILS="boss@example.com", DEV_LOGIN_PRIVATE_NETWORKS=private)
    for addr, ok in cases:
        c = app.test_client()
        r = c.get("/auth/dev", environ_base={"REMOTE_ADDR": addr})
        assert (r.status_code == 200) is ok, (addr, r.status_code)
        if not ok:
            token = csrf_from(app.test_client().get("/auth/dev").get_data(as_text=True))
            assert c.post("/auth/dev", data={"email": "boss@example.com", "csrf_token": token},
                          environ_base={"REMOTE_ADDR": addr}).status_code in (400, 403)


def test_requests_for_other_host_names_are_refused(monkeypatch, client):
    """DNS rebinding: a page on evil.example that resolves to the server must not be able to use it."""
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/", headers={"Host": "localhost"}).status_code == 200
    monkeypatch.setenv("ALLOWED_HOSTS", "pomodoro-abc.a.run.app")
    other = create_app().test_client()
    assert other.get("/healthz", headers={"Host": "pomodoro-abc.a.run.app"}).status_code == 200
