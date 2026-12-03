"""Sign in with Google (OpenID Connect). New accounts need an invite code, except ADMIN_EMAILS.

Flow: /login → /auth/google → Google → /auth/google/callback
  known account            → signed in
  admin email              → account created, signed in
  anyone else              → /join asks for an invite code (15 minutes to enter it)
"""

import ipaddress
import re
import time
import uuid
from urllib.parse import urlsplit
from collections import defaultdict, deque
from datetime import datetime, timezone
from functools import wraps

from authlib.integrations.flask_client import OAuth
from flask import Blueprint, current_app, g, redirect, render_template, request, session, url_for
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app import invites
from app.db import get_db
from app.models import Invite, User

bp = Blueprint("auth", __name__)

GOOGLE_METADATA = "https://accounts.google.com/.well-known/openid-configuration"
PENDING_SECONDS = 15 * 60
ERRORS = {
    "failed": "Google sign-in didn't complete. Please try again.",
    "unverified": "Your Google account's email isn't verified.",
    "expired": "That took too long. Please sign in again.",
    "deleted": "Your account and all its data are deleted.",
    "signed_out": "You're signed out on every device.",
}


def init_app(app):
    app.before_request(load_user)
    if not app.config.get("GOOGLE_LOGIN"):     # local development with DEV_LOGIN only
        return
    oauth = OAuth(app)
    oauth.register(
        "google",
        client_id=app.config["GOOGLE_CLIENT_ID"],
        client_secret=app.config["GOOGLE_CLIENT_SECRET"],
        server_metadata_url=GOOGLE_METADATA,
        client_kwargs={"scope": "openid email profile"},
    )
    app.extensions["pomodoro_oauth"] = oauth


def google():
    return current_app.extensions["pomodoro_oauth"].google


# ---------- who is signed in ----------

def load_user():
    g.user = None
    if request.endpoint in ("static", "views.health"):
        return
    uid = session.get("uid")
    if not uid:
        return
    try:
        user = get_db().get(User, uuid.UUID(uid))
    except ValueError:
        user = None
    if user is None or user.session_epoch != session.get("epoch"):
        session.clear()
        return
    g.user = user


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapper


def safe_next(target: str | None) -> str | None:
    """Only same-site paths like /sessions, never //evil.com or https://…

    Browsers drop tabs and line breaks from URLs and read a backslash as a slash, so "/<tab>/evil.com" or
    "/\\evil.com" would become "//evil.com". Control characters and backslashes are refused outright."""
    if not target or len(target) > 2048 or not target.startswith("/") or target.startswith("//"):
        return None
    if "\\" in target or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in target):
        return None
    parts = urlsplit(target)
    if parts.scheme or parts.netloc:
        return None
    return "/" + target[1:]                          # built on a fixed "/": the visitor can't pick the host


def _sign_in(user: User):
    db = get_db()
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    target = safe_next(session.get("next"))
    session.clear()                      # fresh session: nothing from before sign-in carries over
    session["uid"] = str(user.id)
    session["epoch"] = user.session_epoch
    session.permanent = True
    return redirect(target or url_for("views.home"))


# ---------- invite attempt limit (per instance; enough with 1-2 instances) ----------

def client_key() -> str:
    """The visitor's address for rate limits. IPv6 by its /64: one connection usually has a whole /64, so
    counting single addresses would let one machine look like billions of visitors."""
    addr = request.remote_addr or "?"
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return addr
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


class Limiter:
    def __init__(self, limit: int, window: int):
        self.limit, self.window = limit, window
        self.hits: dict[str, deque] = defaultdict(deque)

    def blocked(self, key: str) -> bool:
        q = self.hits[key]
        while q and q[0] < time.time() - self.window:
            q.popleft()
        return len(q) >= self.limit

    def hit(self, key: str) -> None:
        if len(self.hits) > 5000:          # forget keys with no recent tries, so memory stays small
            cutoff = time.time() - self.window
            for k in [k for k, q in self.hits.items() if not q or q[-1] < cutoff]:
                del self.hits[k]
        self.hits[key].append(time.time())


join_limiter = Limiter(limit=10, window=15 * 60)


# ---------- routes ----------

@bp.get("/login")
def login():
    if g.user is not None:
        return redirect(url_for("views.home"))
    target = safe_next(request.args.get("next"))
    if target:
        session["next"] = target
    code = re.sub(r"[^A-Za-z0-9-]", "", request.args.get("code", ""))[:40]
    if code:                                   # invite link: the code is filled in after Google sign-in
        session["invite_code"] = code
    return render_template("login.html", error=ERRORS.get(request.args.get("error", "")), invited=bool(code))


@bp.get("/auth/google")
def google_start():
    if not current_app.config.get("GOOGLE_LOGIN"):
        return redirect(url_for("auth.dev_login"))
    return google().authorize_redirect(url_for("auth.google_callback", _external=True), prompt="select_account")


# ---------- local development: sign in without Google ----------

# This computer, and (only with DEV_LOGIN_PRIVATE_NETWORKS=1) private networks: RFC 1918, IPv6 unique-local and
# link-local. Not ipaddress.is_private, which also counts documentation ranges such as 203.0.113.0/24.
LOOPBACK = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128")]
PRIVATE_NETWORKS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                                      "fc00::/7", "fe80::/10")]
DEV_EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]{1,190}")


@bp.route("/auth/dev", methods=["GET", "POST"])
def dev_login():
    """Sign in as any email, for running the app on your own computer without a Google OAuth client.

    Only exists with DEV_LOGIN=1, which create_app() refuses unless PUBLIC_URL is http://localhost (or 127.0.0.1)
    with SECURE_COOKIES=0, so it can't be switched on for a site other people reach. New accounts skip the
    invite step; emails in ADMIN_EMAILS become admins, as with Google. Never expose a DEV_LOGIN server to a
    network you don't trust."""
    from flask import abort
    if not current_app.config.get("DEV_LOGIN"):
        abort(404)
    # Even with DEV_LOGIN on, only from this computer (plus private networks if DEV_LOGIN_PRIVATE_NETWORKS=1, for
    # Docker's bridge): a server started with its port open to the internet still won't let strangers sign in.
    try:
        ip = ipaddress.ip_address(request.remote_addr or "")
    except ValueError:
        abort(403)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    allowed = LOOPBACK + (PRIVATE_NETWORKS if current_app.config.get("DEV_LOGIN_PRIVATE_NETWORKS") else [])
    if not any(ip in net for net in allowed):
        abort(403)
    error = None
    if request.method == "POST":                     # CSRF is checked by Flask-WTF before we get here
        email = (request.form.get("email") or "").strip().lower()
        if not DEV_EMAIL.fullmatch(email):
            error = "Enter an email address."
        else:
            db = get_db()
            sub = "dev:" + email
            user = db.scalar(select(User).where(User.google_sub == sub))
            created = user is None
            if created:
                admin = email in current_app.config["ADMIN_EMAILS"]
                user = User(google_sub=sub, email=email, name=email.split("@")[0], is_admin=admin,
                            plan="plus" if admin else "basic")
                db.add(user)
                db.flush()
            resp = _sign_in(user)
            if created:
                session["welcome"] = True             # Today shows the getting-started steps
            return resp
    return render_template("dev_login.html", error=error), (400 if error else 200)


@bp.get("/auth/google/callback")
def google_callback():
    try:
        token = google().authorize_access_token()   # checks state, nonce and the ID token signature
    except Exception as e:                           # denied consent, bad state, network…
        current_app.logger.warning("google sign-in failed: %s", type(e).__name__)
        return redirect(url_for("auth.login", error="failed"))

    info = token.get("userinfo") or {}
    sub = info.get("sub")
    email = (info.get("email") or "").strip().lower()
    name = (info.get("name") or "").strip()[:200]
    if not sub or not email or info.get("email_verified") is not True:
        return redirect(url_for("auth.login", error="unverified"))

    db = get_db()
    user = db.scalar(select(User).where(User.google_sub == sub))
    if user is not None:
        user.email = email
        user.name = name or user.name
        return _sign_in(user)

    if email in current_app.config["ADMIN_EMAILS"]:
        user = User(google_sub=sub, email=email, name=name, is_admin=True, plan="plus")
        db.add(user)
        try:
            db.flush()
        except IntegrityError:            # same account signing up twice at once
            db.rollback()
            return redirect(url_for("auth.login", error="failed"))
        return _sign_in(user)

    keep = {k: session[k] for k in ("next", "invite_code") if session.get(k)}
    session.clear()
    session.update(keep)
    session["pending"] = {"sub": sub, "email": email, "name": name, "at": int(time.time())}
    return redirect(url_for("auth.join"))


@bp.route("/join", methods=["GET", "POST"])
def join():
    pending = session.get("pending")
    if not pending or time.time() - pending.get("at", 0) > PENDING_SECONDS:
        session.pop("pending", None)
        return redirect(url_for("auth.login", error="expired"))

    error, status = None, 200
    if request.method == "POST":
        keys = ("sub:" + pending["sub"], "ip:" + client_key())
        if any(join_limiter.blocked(k) for k in keys):
            return render_template("join.html", email=pending["email"],
                                   error="Too many tries. Wait 15 minutes."), 429
        db = get_db()
        redeemed = invites.redeem(db, request.form.get("code", ""))
        if redeemed is None:
            db.rollback()
            for k in keys:
                join_limiter.hit(k)
            error, status = "That code isn't valid, has expired, or was already used.", 400
        else:
            invite_id, plan = redeemed
            user = User(google_sub=pending["sub"], email=pending["email"], name=pending["name"], plan=plan)
            db.add(user)
            try:
                db.flush()
                db.execute(update(Invite).where(Invite.id == invite_id).values(used_by=user.id))
                db.commit()
            except IntegrityError:        # this Google account already has an account
                db.rollback()             # invite stays unused
                session.pop("pending", None)
                return redirect(url_for("auth.login", error="failed"))
            session.pop("pending", None)
            resp = _sign_in(user)
            session["welcome"] = True                 # Today shows the getting-started steps
            return resp

    return render_template("join.html", email=pending["email"], error=error,
                           code=request.form.get("code") or session.get("invite_code", "")), status


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
