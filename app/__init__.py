"""Pomodoro: study sessions planned with Claude, run on the web.

create_app() builds the Flask app from environment variables (see .env.example).
"""

import os
from datetime import timedelta
from urllib.parse import urlsplit

from flask import Flask, g, request
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from app import db

csrf = CSRFProtect()

REQUIRED = ("SECRET_KEY", "DATABASE_URL", "PUBLIC_URL")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


def _flag(env, name: str, default: str = "0") -> bool:
    return env.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def _config_from_env(env) -> dict:
    secure = env.get("SECURE_COOKIES", "1") != "0"
    return {
        "SECRET_KEY": env.get("SECRET_KEY", ""),
        "DATABASE_URL": env.get("DATABASE_URL", ""),
        "GOOGLE_CLIENT_ID": env.get("GOOGLE_CLIENT_ID", ""),
        "GOOGLE_CLIENT_SECRET": env.get("GOOGLE_CLIENT_SECRET", ""),
        # Where people reach the site, e.g. https://pomodoro.example.com (no trailing slash).
        # It names the OAuth issuer and the connector URL (PUBLIC_URL + /mcp).
        "PUBLIC_URL": env.get("PUBLIC_URL", "").strip().strip('"').rstrip("/"),
        # Emails that may sign up without an invite and get admin rights (you).
        "ADMIN_EMAILS": {e.strip().lower() for e in env.get("ADMIN_EMAILS", "").split(",") if e.strip()},
        "SECURE_COOKIES": secure,
        # __Host- cookies can't be set by subdomains or over plain http.
        "SESSION_COOKIE_NAME": "__Host-pomodoro" if secure else "pomodoro",
        "SESSION_COOKIE_SECURE": secure,
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",   # Lax, so the cookie survives the redirect back from Google
        "PERMANENT_SESSION_LIFETIME": timedelta(days=30),
        "WTF_CSRF_TIME_LIMIT": None,        # token lives as long as the session
        "MAX_CONTENT_LENGTH": 1024 * 1024,      # long notes (up to 200,000 characters) are posted from the editor
        # Optional: where "Request access" on the landing page sends an email. Empty: the button is hidden.
        "REQUEST_EMAIL": env.get("REQUEST_EMAIL", "").strip(),
        # The GitHub repo whose .claude-plugin/marketplace.json lists the Claude plugin, and that marketplace's name.
        "PLUGIN_MARKETPLACE": env.get("PLUGIN_MARKETPLACE", "tayyipcanbay/pomodoro").strip(),
        "PLUGIN_MARKETPLACE_NAME": env.get("PLUGIN_MARKETPLACE_NAME", "tayyipcanbay").strip(),
        # Local development only: sign in with any email, no Google needed (see app/auth.py → dev_login).
        # Refused at startup unless the site runs on plain http://localhost.
        "DEV_LOGIN": _flag(env, "DEV_LOGIN"),
        # Dev sign-in answers only visitors on this computer (loopback). 1 also lets private-network addresses in,
        # which Docker needs: there the visitor shows up as the bridge gateway (172.17.0.1). compose.yaml sets it
        # and publishes the port on 127.0.0.1 only. Never with a port open to other machines: Docker Desktop,
        # rootless port forwarding and some load balancers make internet visitors look private too.
        "DEV_LOGIN_PRIVATE_NETWORKS": _flag(env, "DEV_LOGIN_PRIVATE_NETWORKS"),
        # Reverse proxies in front of the app that set X-Forwarded-For/Proto: 1 on Cloud Run (its front end),
        # 0 when people reach uvicorn directly. Too high a number lets clients fake their IP for rate limits.
        "PROXY_HOPS": int(env.get("PROXY_HOPS", "1") or 0),
        # Other host names the site answers to besides PUBLIC_URL's (comma-separated), e.g. the run.app address.
        # Requests for any other Host get 400, so a DNS-rebinding page can't talk to the app.
        "ALLOWED_HOSTS": [h.strip().lower() for h in env.get("ALLOWED_HOSTS", "").split(",") if h.strip()],
    }


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.update(_config_from_env(os.environ))
    if overrides:
        app.config.update(overrides)

    missing = [k for k in REQUIRED if not app.config.get(k)]
    google = bool(app.config["GOOGLE_CLIENT_ID"] and app.config["GOOGLE_CLIENT_SECRET"])
    if not google and not app.config["DEV_LOGIN"]:
        missing.append("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET (or DEV_LOGIN=1 for local development)")
    if missing:
        raise RuntimeError("Missing settings: " + ", ".join(missing))
    app.config["GOOGLE_LOGIN"] = google
    if app.config["DEV_LOGIN"]:
        host = urlsplit(app.config["PUBLIC_URL"]).hostname or ""
        if app.config["SECURE_COOKIES"] or not app.config["PUBLIC_URL"].startswith("http://") \
                or (host not in LOCAL_HOSTS and f"[{host}]" not in LOCAL_HOSTS):
            raise RuntimeError("DEV_LOGIN=1 only works on a local site: PUBLIC_URL=http://localhost:… and SECURE_COOKIES=0")
    if not 0 <= app.config["PROXY_HOPS"] <= 5:
        raise RuntimeError("PROXY_HOPS must be between 0 and 5")
    if app.config["DEV_LOGIN"] and app.config["PROXY_HOPS"]:
        # Dev sign-in also checks that the visitor is on this computer (auth.dev_login);
        # behind a proxy that address would come from a header anyone can set.
        raise RuntimeError("DEV_LOGIN=1 needs PROXY_HOPS=0 (people reach the app directly, not through a proxy)")
    public_host = urlsplit(app.config["PUBLIC_URL"]).hostname or ""
    app.config["TRUSTED_HOSTS"] = [public_host, *app.config["ALLOWED_HOSTS"]] + (
        ["localhost", "127.0.0.1", "::1"] if app.config["DEV_LOGIN"] else [])
    if len(app.config["SECRET_KEY"]) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 characters")
    if app.config["SECURE_COOKIES"] and not app.config["PUBLIC_URL"].startswith("https://"):
        raise RuntimeError("PUBLIC_URL must start with https://")

    # Cloud Run sits behind one Google proxy that sets X-Forwarded-For/Proto (PROXY_HOPS=1, the default).
    if app.config["PROXY_HOPS"]:
        hops = app.config["PROXY_HOPS"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops)

    db.init_app(app)
    csrf.init_app(app)

    from app import account, admin, api, auth, career_web, chains_web, edit_web, notes_web, oauth, plan_web, views
    auth.init_app(app)
    app.register_blueprint(auth.bp)
    app.register_blueprint(oauth.bp)
    app.register_blueprint(notes_web.bp)
    app.register_blueprint(plan_web.bp)
    app.register_blueprint(chains_web.bp)
    app.register_blueprint(career_web.bp)
    app.register_blueprint(account.bp)
    app.register_blueprint(edit_web.bp)
    csrf.exempt(oauth.register)      # called by apps, not browsers; no cookies involved
    csrf.exempt(oauth.token)
    app.register_blueprint(views.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(api.bp)

    @app.before_request
    def check_host():
        # Flask checks TRUSTED_HOSTS only when something reads request.host; read it for every request, so a
        # request naming another host (DNS rebinding, Host header tricks) always gets 400.
        _ = request.host

    @app.after_request
    def security_headers(resp):
        # The OAuth consent form redirects back to the app (e.g. claude.ai), so that one page allows its origin.
        form_action = " ".join(["'self'", *([g.csp_form_action] if getattr(g, "csp_form_action", None) else [])])
        # A route may tighten this (figure SVGs: nothing may load or run, and the document is sandboxed).
        resp.headers["Content-Security-Policy"] = getattr(g, "csp_override", None) or (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            f"object-src 'none'; base-uri 'none'; form-action {form_action}; frame-ancestors 'none'"
        )
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        # same-origin: browsers send Referer only to us. Flask-WTF needs it to accept forms over https.
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        if app.config["SECURE_COOKIES"]:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        if getattr(g, "cache_control", None):            # immutable content (figures are addressed by their hash)
            resp.headers["Cache-Control"] = g.cache_control
        elif getattr(g, "user", None) is not None or request.path.startswith(("/auth", "/join", "/admin", "/oauth")):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    return app
