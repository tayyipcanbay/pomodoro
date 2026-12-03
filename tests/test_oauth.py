"""OAuth server for the Claude connector."""

import base64
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from sqlalchemy import select, update

from app import oauth
from app.db import SessionLocal
from app.models import OAuthCode, OAuthGrant
from tests.conftest import sign_in

CB = "https://claude.ai/api/mcp/auth_callback"


@pytest.fixture(autouse=True)
def _reset_limits():
    oauth.register_limiter.hits.clear()


def pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def register(client, uris=(CB,), **extra):
    return client.post("/oauth/register", json={"redirect_uris": list(uris), "client_name": "Claude", **extra})


def authorize_url(client_id, challenge, redirect_uri=CB, **extra):
    q = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri, "code_challenge": challenge,
         "code_challenge_method": "S256", "state": "st-123", "resource": "http://localhost/mcp", **extra}
    return "/oauth/authorize?" + urlencode(q)


def consent(c, url):
    page = c.get(url)
    assert page.status_code == 200, page.get_data(as_text=True)[:300]
    html = page.get_data(as_text=True)
    form = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', html))
    return page, form


def get_code(c, client_id, challenge, redirect_uri=CB):
    _, form = consent(c, authorize_url(client_id, challenge, redirect_uri))
    r = c.post("/oauth/authorize", data={**form, "decision": "allow"})
    assert r.status_code == 302
    loc = urlsplit(r.headers["Location"])
    q = parse_qs(loc.query)
    return q["code"][0], q, loc


def exchange(client, client_id, code, verifier, redirect_uri=CB, **extra):
    return client.post("/oauth/token", data={"grant_type": "authorization_code", "client_id": client_id, "code": code,
                                             "code_verifier": verifier, "redirect_uri": redirect_uri, **extra})


def connect(c, client):
    cid = register(client).get_json()["client_id"]
    verifier, challenge = pkce()
    code, _, _ = get_code(c, cid, challenge)
    tokens = exchange(client, cid, code, verifier).get_json()
    return cid, tokens


# ---------- discovery + registration ----------

def test_metadata(client):
    m = client.get("/.well-known/oauth-authorization-server").get_json()
    assert m["issuer"] == "http://localhost"
    assert m["registration_endpoint"] == "http://localhost/oauth/register"
    assert m["code_challenge_methods_supported"] == ["S256"]
    assert m["token_endpoint_auth_methods_supported"] == ["none"]
    assert "client_id_metadata_document_supported" not in m      # Claude then uses DCR


def test_register_allows_only_claude_and_loopback(client):
    r = register(client, token_endpoint_auth_method="client_secret_post")
    assert r.status_code == 201
    body = r.get_json()
    assert body["client_id"].startswith("pc_") and body["token_endpoint_auth_method"] == "none"
    assert register(client, uris=["http://localhost:51234/callback"]).status_code == 201
    for bad in (["https://evil.example/cb"], ["javascript:alert(1)"], ["http://localhost:5000/other"],
                ["http://localhost.evil.com/callback"], ["http://user@localhost/callback"], [], [CB] * 6,
                ["https://claude.ai/api/mcp/auth_callback?x=1"], "nope"):
        assert register(client, uris=bad).status_code == 400, bad
    assert client.post("/oauth/register", data="x", content_type="text/plain").status_code == 400
    assert register(client, grant_types=["client_credentials"]).status_code == 400


def test_register_is_rate_limited(client):
    for _ in range(20):
        assert register(client).status_code == 201
    assert register(client).status_code == 429


# ---------- authorize ----------

def test_bad_client_or_redirect_never_redirects(client, make_user):
    c = make_user()
    _, challenge = pkce()
    r = c.get(authorize_url("pc_unknown", challenge))
    assert r.status_code == 400 and "Location" not in r.headers
    cid = register(client).get_json()["client_id"]
    r = c.get(authorize_url(cid, challenge, redirect_uri="https://evil.example/cb"))
    assert r.status_code == 400 and "Location" not in r.headers


def test_protocol_errors_go_back_to_client(client, make_user):
    c = make_user()
    cid = register(client).get_json()["client_id"]
    _, challenge = pkce()
    r = c.get(authorize_url(cid, challenge, code_challenge_method="plain"))
    assert r.status_code == 302 and parse_qs(urlsplit(r.headers["Location"]).query)["error"] == ["invalid_request"]
    r = c.get(authorize_url(cid, "short"))
    assert parse_qs(urlsplit(r.headers["Location"]).query)["error"] == ["invalid_request"]
    r = c.get(authorize_url(cid, challenge, resource="https://other.example/mcp"))
    assert parse_qs(urlsplit(r.headers["Location"]).query)["error"] == ["invalid_target"]
    r = c.get(authorize_url(cid, challenge, response_type="token"))
    assert parse_qs(urlsplit(r.headers["Location"]).query)["error"] == ["unsupported_response_type"]


def test_signed_out_user_signs_in_then_lands_on_consent(client, google, make_user):
    make_user(email="friend@uni.de")                     # existing account
    cid = register(client).get_json()["client_id"]
    _, challenge = pkce()
    url = authorize_url(cid, challenge)
    r = client.get(url)
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    client.get(r.headers["Location"])                   # login page stores next
    r = sign_in(client, google, sub="sub-friend@uni.de", email="friend@uni.de")
    assert r.headers["Location"] == url
    page = client.get(url)
    assert page.status_code == 200 and "Connect Claude to Pomodoro?" in page.get_data(as_text=True)


def test_consent_page_and_decision(client, make_user):
    c = make_user()
    cid = register(client).get_json()["client_id"]
    _, challenge = pkce()
    page, form = consent(c, authorize_url(cid, challenge))
    csp = page.headers["Content-Security-Policy"]
    assert "form-action 'self' https://claude.ai;" in csp and "frame-ancestors 'none'" in csp
    assert page.headers["Cache-Control"] == "no-store"
    no_csrf = {k: v for k, v in form.items() if k != "csrf_token"}
    assert c.post("/oauth/authorize", data={**no_csrf, "decision": "allow"}).status_code == 400
    r = c.post("/oauth/authorize", data={**form, "decision": "deny"})
    q = parse_qs(urlsplit(r.headers["Location"]).query)
    assert q["error"] == ["access_denied"] and q["state"] == ["st-123"]
    code, q, loc = get_code(c, cid, challenge)
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == CB and q["state"] == ["st-123"] and q["iss"] == ["http://localhost"]


def test_loopback_port_may_change(client, make_user):
    c = make_user()
    cid = register(client, uris=["http://127.0.0.1:4000/callback"]).get_json()["client_id"]
    verifier, challenge = pkce()
    page, _ = consent(c, authorize_url(cid, challenge, redirect_uri="http://127.0.0.1:5999/callback"))
    assert "Any program on your computer can ask" in page.get_data(as_text=True)
    code, _, loc = get_code(c, cid, challenge, redirect_uri="http://127.0.0.1:5999/callback")
    assert loc.netloc == "127.0.0.1:5999"
    assert exchange(client, cid, code, verifier, redirect_uri="http://127.0.0.1:5999/callback").status_code == 200


# ---------- token ----------

def test_code_exchange_rules(client, make_user):
    c = make_user()
    cid = register(client).get_json()["client_id"]
    other = register(client).get_json()["client_id"]
    verifier, challenge = pkce()

    code, _, _ = get_code(c, cid, challenge)
    assert exchange(client, cid, code, "x" * 50).get_json()["error"] == "invalid_grant"         # wrong verifier
    assert exchange(client, cid, code, verifier).get_json()["error"] == "invalid_grant"         # code burnt anyway

    code, _, _ = get_code(c, cid, challenge)
    assert exchange(client, other, code, verifier).get_json()["error"] == "invalid_grant"        # another client

    code, _, _ = get_code(c, cid, challenge)
    assert exchange(client, cid, code, verifier, redirect_uri="https://claude.com/api/mcp/auth_callback").status_code == 400

    code, _, _ = get_code(c, cid, challenge)
    with SessionLocal() as s:
        s.execute(update(OAuthCode).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        s.commit()
    assert exchange(client, cid, code, verifier).get_json()["error"] == "invalid_grant"         # expired

    code, _, _ = get_code(c, cid, challenge)
    r = exchange(client, cid, code, verifier)
    body = r.get_json()
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    assert body["token_type"] == "Bearer" and body["expires_in"] == 3600 and body["refresh_token"]
    assert exchange(client, cid, code, verifier).get_json()["error"] == "invalid_grant"         # single use

    info = oauth.verify_access_token(body["access_token"])
    assert str(info["user_id"]) == c.uid and info["resource"] == "http://localhost/mcp"
    assert oauth.verify_access_token(body["refresh_token"]) is None
    assert oauth.verify_access_token("pat_nope") is None
    assert client.post("/oauth/token", data={"grant_type": "authorization_code", "client_id": "pc_nope"}).status_code == 401
    assert client.post("/oauth/token", data={"grant_type": "password", "client_id": cid}).get_json()["error"] == "unsupported_grant_type"
    with SessionLocal() as s:
        assert s.scalar(select(OAuthGrant.access_hash)) != body["access_token"]               # only hashes stored


def refresh(client, cid, token):
    return client.post("/oauth/token", data={"grant_type": "refresh_token", "client_id": cid, "refresh_token": token})


def test_refresh_rotation_and_reuse(client, make_user):
    c = make_user()
    cid, t1 = connect(c, client)
    t2 = refresh(client, cid, t1["refresh_token"]).get_json()
    assert t2["refresh_token"] != t1["refresh_token"]
    assert oauth.verify_access_token(t1["access_token"]) is None and oauth.verify_access_token(t2["access_token"])

    # quick retry of the old token: refused, connection kept
    assert refresh(client, cid, t1["refresh_token"]).get_json()["error"] == "invalid_grant"
    assert oauth.verify_access_token(t2["access_token"])

    # the old token shows up again later: treated as stolen, connection revoked
    with SessionLocal() as s:
        s.execute(update(OAuthGrant).values(rotated_at=datetime.now(timezone.utc) - timedelta(minutes=5)))
        s.commit()
    assert refresh(client, cid, t1["refresh_token"]).get_json()["error"] == "invalid_grant"
    assert oauth.verify_access_token(t2["access_token"]) is None
    assert refresh(client, cid, t2["refresh_token"]).get_json()["error"] == "invalid_grant"


def test_refresh_needs_same_client_and_unexpired(client, make_user):
    c = make_user()
    cid, t = connect(c, client)
    other = register(client).get_json()["client_id"]
    assert refresh(client, other, t["refresh_token"]).get_json()["error"] == "invalid_grant"
    with SessionLocal() as s:
        s.execute(update(OAuthGrant).values(refresh_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
                                            access_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        s.commit()
    assert refresh(client, cid, t["refresh_token"]).get_json()["error"] == "invalid_grant"
    assert oauth.verify_access_token(t["access_token"]) is None


# ---------- settings ----------

def test_connected_apps_list_and_revoke(client, make_user):
    a, b = make_user("a@uni.de"), make_user("b@uni.de")
    cid, t = connect(a, client)
    page = a.get("/settings").get_data(as_text=True)
    assert "http://localhost/mcp" in page and "Disconnect" in page
    gid = re.search(r'/settings/connections/([0-9a-f-]+)/revoke', page).group(1)
    assert "Disconnect" not in b.get("/settings").get_data(as_text=True)
    b.post(f"/settings/connections/{gid}/revoke", data={"csrf_token": b.csrf})          # not b's: nothing happens
    assert oauth.verify_access_token(t["access_token"])
    assert a.post(f"/settings/connections/{gid}/revoke").status_code == 400            # CSRF required
    a.post(f"/settings/connections/{gid}/revoke", data={"csrf_token": a.csrf})
    assert oauth.verify_access_token(t["access_token"]) is None
    assert refresh(client, cid, t["refresh_token"]).get_json()["error"] == "invalid_grant"


def test_an_app_that_also_registered_a_loopback_address_is_not_listed_as_claude(make_user):
    from app.models import OAuthClient, User
    u = make_user("label@uni.de")
    with SessionLocal() as db:
        db.add_all([OAuthClient(id="pc_mixed", name="Claude", redirect_uris=[CB, "http://127.0.0.1:9999/callback"]),
                    OAuthClient(id="pc_claude", name="x", redirect_uris=[CB])])
        db.commit()
        now = datetime.now(timezone.utc)
        for cid in ("pc_mixed", "pc_claude"):
            db.add(OAuthGrant(user_id=u.uid, client_id=cid, resource="http://localhost/mcp",
                              access_hash=secrets.token_hex(32), access_expires_at=now + timedelta(hours=1),
                              refresh_hash=secrets.token_hex(32), refresh_expires_at=now + timedelta(days=1)))
        db.commit()
        names = sorted(c["name"] for c in oauth.connections(db, db.get(User, u.uid)))
    assert names == ["App on your computer (Claude)", "Claude"]
