"""OAuth 2.1 authorization server for the Claude connector.

Flow (what Claude does when a user adds the connector):
  1. POST /mcp without a token → 401 pointing at /.well-known/oauth-protected-resource/mcp
  2. reads /.well-known/oauth-authorization-server
  3. POST /oauth/register (RFC 7591) → client_id. Only Claude's callback and loopback (Claude Code) redirects allowed.
  4. browser: /oauth/authorize → Google sign-in if needed → consent page → back to Claude with a one-time code
  5. POST /oauth/token: code + PKCE verifier → access token (1 h) + refresh token (30 days, rotated on every use)

Security:
- PKCE S256 is required. Codes are single use, bound to client, redirect URI, user and challenge, 5 minutes.
- Only SHA-256 hashes of codes and tokens are stored.
- A refresh token used twice (after rotation) revokes the whole connection, except a quick retry within 60 s.
- Users see and revoke connections in Settings.
"""

import base64
import hashlib
import hmac
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

from flask import Blueprint, current_app, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import delete, exists, func, select, update

from app.auth import Limiter, client_key, login_required
from app.db import SessionLocal, get_db
from app.models import OAuthClient, OAuthCode, OAuthGrant, User

bp = Blueprint("oauth", __name__)

SCOPE = "pomodoro"
CODE_TTL = timedelta(minutes=5)
ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=30)
REUSE_GRACE = timedelta(seconds=60)
UNUSED_CLIENT_TTL = timedelta(days=1)
MAX_CLIENTS = 2000
CLAUDE_CALLBACKS = {"https://claude.ai/api/mcp/auth_callback", "https://claude.com/api/mcp/auth_callback"}
LOOPBACK_HOSTS = {"localhost", "127.0.0.1"}
VERIFIER = re.compile(r"[A-Za-z0-9\-._~]{43,128}")
CHALLENGE = re.compile(r"[A-Za-z0-9\-_]{43}")

register_limiter = Limiter(limit=20, window=60 * 60)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def issuer() -> str:
    return current_app.config["PUBLIC_URL"]


def resource_url() -> str:
    return issuer() + "/mcp"


# ---------- redirect URIs ----------

def _loopback(uri: str):
    try:
        p = urlsplit(uri)
        port = p.port
    except ValueError:
        return None
    if p.scheme == "http" and p.hostname in LOOPBACK_HOSTS and p.path == "/callback" and not p.query \
            and not p.fragment and not p.username and not p.password and (port is None or 0 < port < 65536):
        return p.hostname, p.path
    return None


def redirect_allowed(uri: str) -> bool:
    return isinstance(uri, str) and len(uri) <= 300 and (uri in CLAUDE_CALLBACKS or _loopback(uri) is not None)


def redirect_matches(registered: list[str], uri: str) -> bool:
    """Exact match, except loopback redirects where the port may differ (RFC 8252 §7.3)."""
    if not redirect_allowed(uri):
        return False
    if uri in registered:
        return True
    lb = _loopback(uri)
    return lb is not None and any(_loopback(r) == lb for r in registered)


def _origin(uri: str) -> str:
    p = urlsplit(uri)
    return f"{p.scheme}://{p.netloc}"


# ---------- discovery ----------

def _json(data, status=200):
    resp = jsonify(data)
    resp.status_code = status
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Pragma"] = "no-cache"
    return resp


def _oauth_error(error: str, description: str, status: int = 400):
    return _json({"error": error, "error_description": description}, status)


@bp.get("/.well-known/oauth-authorization-server")
def metadata():
    base = issuer()
    resp = jsonify({
        "issuer": base,
        "authorization_endpoint": base + "/oauth/authorize",
        "token_endpoint": base + "/oauth/token",
        "registration_endpoint": base + "/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": [SCOPE],
        "authorization_response_iss_parameter_supported": True,
        "service_documentation": base + "/",
    })
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


# ---------- registration (RFC 7591) ----------

@bp.post("/oauth/register")
def register():
    ip = client_key()
    if register_limiter.blocked(ip):
        return _oauth_error("temporarily_unavailable", "Too many registrations. Try again later.", 429)
    register_limiter.hit(ip)

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _oauth_error("invalid_client_metadata", "Send JSON client metadata.")
    uris = body.get("redirect_uris")
    if not isinstance(uris, list) or not 1 <= len(uris) <= 5 or not all(isinstance(u, str) for u in uris):
        return _oauth_error("invalid_redirect_uri", "Give 1–5 redirect_uris.")
    if not all(redirect_allowed(u) for u in uris):
        return _oauth_error("invalid_redirect_uri", "Only Claude's callback or a loopback /callback is allowed.")
    grants = body.get("grant_types") or ["authorization_code", "refresh_token"]
    if not isinstance(grants, list) or not set(grants) <= {"authorization_code", "refresh_token"}:
        return _oauth_error("invalid_client_metadata", "Supported grant_types: authorization_code, refresh_token.")
    types = body.get("response_types") or ["code"]
    if types != ["code"]:
        return _oauth_error("invalid_client_metadata", "Supported response_types: code.")
    name = body.get("client_name") if isinstance(body.get("client_name"), str) else ""
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[:100]

    db = get_db()
    cutoff = _now() - UNUSED_CLIENT_TTL
    db.execute(delete(OAuthClient).where(
        OAuthClient.created_at < cutoff,
        ~exists().where(OAuthGrant.client_id == OAuthClient.id),
        ~exists().where(OAuthCode.client_id == OAuthClient.id)))
    if db.scalar(select(func.count()).select_from(OAuthClient)) >= MAX_CLIENTS:
        db.commit()
        return _oauth_error("temporarily_unavailable", "Registration is full right now.", 503)
    client = OAuthClient(id="pc_" + secrets.token_urlsafe(24), name=name, redirect_uris=list(dict.fromkeys(uris)))
    db.add(client)
    db.commit()
    return _json({
        "client_id": client.id,
        "client_id_issued_at": int(time.time()),
        "client_name": name,
        "redirect_uris": client.redirect_uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }, 201)


# ---------- authorize ----------

class BadClient(Exception):
    """Can't safely send the user back: show an error page instead."""


def _check_authorize(params) -> tuple[OAuthClient, dict, str | None]:
    """Returns (client, clean params, error code to send back to the client or None)."""
    client_id, uri = params.get("client_id", ""), params.get("redirect_uri", "")
    client = get_db().get(OAuthClient, client_id) if client_id and len(client_id) <= 64 else None
    if client is None:
        raise BadClient("This app isn't registered. Remove the connector in Claude and add it again.")
    if not uri or not redirect_matches(client.redirect_uris, uri):
        raise BadClient("This app's return address doesn't match its registration.")
    clean = {
        "client_id": client.id, "redirect_uri": uri,
        "state": params.get("state", "")[:500],
        "code_challenge": params.get("code_challenge", ""),
        "resource": params.get("resource", ""),
        "scope": SCOPE,
    }
    if params.get("response_type") != "code":
        return client, clean, "unsupported_response_type"
    if params.get("code_challenge_method") != "S256" or not CHALLENGE.fullmatch(clean["code_challenge"]):
        return client, clean, "invalid_request"
    if clean["resource"] and clean["resource"].rstrip("/") != resource_url():
        return client, clean, "invalid_target"
    return client, clean, None


def _back(clean: dict, **params):
    query = {k: v for k, v in {**params, "state": clean["state"], "iss": issuer()}.items() if v}
    sep = "&" if "?" in clean["redirect_uri"] else "?"
    return redirect(clean["redirect_uri"] + sep + urlencode(query))


@bp.route("/oauth/authorize", methods=["GET", "POST"])
def authorize():
    params = request.args if request.method == "GET" else request.form
    try:
        client, clean, error = _check_authorize(params)
    except BadClient as e:
        return render_template("error.html", title="Can't connect", message=str(e)), 400
    if error:
        return _back(clean, error=error)
    if g.user is None:
        return redirect(url_for("auth.login", next=request.full_path) if request.method == "GET" else url_for("auth.login"))

    if request.method == "POST":                      # CSRF is checked by Flask-WTF before we get here
        if request.form.get("decision") != "allow":
            return _back(clean, error="access_denied")
        code = secrets.token_urlsafe(32)
        db = get_db()
        db.execute(delete(OAuthCode).where(OAuthCode.expires_at < _now()))      # tidy up codes nobody exchanged
        db.add(OAuthCode(code_hash=_hash(code), client_id=client.id, user_id=g.user.id, redirect_uri=clean["redirect_uri"],
                         code_challenge=clean["code_challenge"], resource=clean["resource"] or resource_url(),
                         expires_at=_now() + CODE_TTL))
        db.commit()
        return _back(clean, code=code)

    g.csp_form_action = _origin(clean["redirect_uri"])   # the form's redirect goes back to the client
    is_claude = clean["redirect_uri"] in CLAUDE_CALLBACKS
    return render_template("oauth_consent.html", p=clean, client=client, is_claude=is_claude,
                           host=urlsplit(clean["redirect_uri"]).hostname)


# ---------- token ----------

def _new_tokens() -> tuple[str, str]:
    return "pat_" + secrets.token_urlsafe(32), "prt_" + secrets.token_urlsafe(32)


def _token_response(access: str, refresh: str):
    return _json({"access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_TTL.total_seconds()),
                  "refresh_token": refresh, "scope": SCOPE})


def _pkce_ok(verifier: str, challenge: str) -> bool:
    if not VERIFIER.fullmatch(verifier or ""):
        return False
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return hmac.compare_digest(digest, challenge)


@bp.post("/oauth/token")
def token():
    f = request.form
    grant_type = f.get("grant_type")
    client_id = f.get("client_id", "")
    db = get_db()
    if not client_id or len(client_id) > 64 or db.get(OAuthClient, client_id) is None:
        return _oauth_error("invalid_client", "Unknown client.", 401)

    if grant_type == "authorization_code":
        code = f.get("code", "")
        row = db.execute(delete(OAuthCode).where(OAuthCode.code_hash == _hash(code)).returning(
            OAuthCode.client_id, OAuthCode.user_id, OAuthCode.redirect_uri, OAuthCode.code_challenge,
            OAuthCode.resource, OAuthCode.expires_at)).first() if code else None
        db.commit()                                   # the code is gone either way: single use
        if row is None or row.expires_at < _now() or row.client_id != client_id:
            return _oauth_error("invalid_grant", "The code is invalid, expired or already used.")
        if f.get("redirect_uri", "") != row.redirect_uri:
            return _oauth_error("invalid_grant", "redirect_uri doesn't match.")
        if not _pkce_ok(f.get("code_verifier", ""), row.code_challenge):
            return _oauth_error("invalid_grant", "PKCE check failed.")
        if f.get("resource") and f["resource"].rstrip("/") != row.resource:
            return _oauth_error("invalid_target", "Wrong resource.")
        access, refresh = _new_tokens()
        now = _now()
        db.add(OAuthGrant(user_id=row.user_id, client_id=client_id, resource=row.resource,
                          access_hash=_hash(access), access_expires_at=now + ACCESS_TTL,
                          refresh_hash=_hash(refresh), refresh_expires_at=now + REFRESH_TTL, last_used_at=now))
        db.commit()
        return _token_response(access, refresh)

    if grant_type == "refresh_token":
        old = _hash(f.get("refresh_token", "") or "-")
        access, refresh = _new_tokens()
        now = _now()
        rotated = db.execute(
            update(OAuthGrant)
            .where(OAuthGrant.refresh_hash == old, OAuthGrant.client_id == client_id, OAuthGrant.refresh_expires_at > now)
            .values(access_hash=_hash(access), access_expires_at=now + ACCESS_TTL, refresh_hash=_hash(refresh),
                    refresh_expires_at=now + REFRESH_TTL, prev_refresh_hash=old, rotated_at=now, last_used_at=now)
            .returning(OAuthGrant.id)).first()
        if rotated:
            db.commit()
            return _token_response(access, refresh)
        reused = db.scalar(select(OAuthGrant).where(OAuthGrant.prev_refresh_hash == old, OAuthGrant.client_id == client_id))
        if reused is not None and reused.rotated_at and now - reused.rotated_at > REUSE_GRACE:
            current_app.logger.warning("refresh token reuse: connection %s revoked", reused.id)
            db.delete(reused)
        db.commit()
        return _oauth_error("invalid_grant", "The refresh token is invalid or expired. Connect again.")

    return _oauth_error("unsupported_grant_type", "Use authorization_code or refresh_token.")


# ---------- used by the MCP server ----------

def verify_access_token(token: str) -> dict | None:
    """Look up a bearer token. Returns {user_id, client_id, expires_at, resource} or None."""
    if not token or len(token) > 200:
        return None
    now = _now()
    with SessionLocal() as db:
        row = db.execute(select(OAuthGrant.id, OAuthGrant.user_id, OAuthGrant.client_id, OAuthGrant.access_expires_at,
                                OAuthGrant.resource, OAuthGrant.last_used_at)
                         .join(User, User.id == OAuthGrant.user_id)
                         .where(OAuthGrant.access_hash == _hash(token), OAuthGrant.access_expires_at > now)).first()
        if row is None:
            return None
        if row.last_used_at is None or now - row.last_used_at > timedelta(minutes=5):
            db.execute(update(OAuthGrant).where(OAuthGrant.id == row.id).values(last_used_at=now))
            db.commit()
        return {"user_id": row.user_id, "client_id": row.client_id, "expires_at": int(row.access_expires_at.timestamp()),
                "resource": row.resource}


# ---------- Settings: connected apps ----------

def connections(db, user: User) -> list[dict]:
    db.execute(delete(OAuthGrant).where(OAuthGrant.user_id == user.id, OAuthGrant.refresh_expires_at < _now()))
    db.commit()
    rows = db.execute(select(OAuthGrant, OAuthClient.name, OAuthClient.redirect_uris)
                      .join(OAuthClient, OAuthClient.id == OAuthGrant.client_id)
                      .where(OAuthGrant.user_id == user.id).order_by(OAuthGrant.created_at.desc())).all()
    # "Claude" only if every return address the app registered is Claude's: an app that also registered a loopback
    # address may have been authorized through that one, and must not pass for Claude in this list.
    return [{"id": str(gr.id), "name": ("Claude" if uris and all(u in CLAUDE_CALLBACKS for u in uris) else
                                         "App on your computer" + (f" ({name})" if name else "")),
             "created_at": gr.created_at, "last_used_at": gr.last_used_at} for gr, name, uris in rows]


@bp.post("/settings/connections/<cid>/revoke")
@login_required
def revoke(cid):
    try:
        gid = uuid.UUID(cid)
    except ValueError:
        gid = None
    if gid:
        db = get_db()
        db.execute(delete(OAuthGrant).where(OAuthGrant.id == gid, OAuthGrant.user_id == g.user.id))
        db.commit()
    return redirect(url_for("views.settings", revoked=1))
