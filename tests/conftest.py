import os
import re
from urllib.parse import urlsplit

import pytest
from sqlalchemy import text

# A database the tests may wipe. `make db` creates this one; set TEST_DATABASE_URL to use another.
TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql://pomodoro:pomodoro@localhost:5432/pomodoro_test")
# The tests drop every table. Refuse a database whose name doesn't say it's for tests, so a mixed-up
# environment variable can't wipe real data.
if "test" not in urlsplit(TEST_DB).path.lstrip("/"):
    raise SystemExit("TEST_DATABASE_URL must name a test database (its name must contain 'test'), "
                     f"not {urlsplit(TEST_DB).path.lstrip('/')!r}")
# The same settings for every run, whatever the shell (or `make`, which exports .env) has set.
for _name in ("DEV_LOGIN", "PROXY_HOPS", "REQUEST_EMAIL", "PLUGIN_MARKETPLACE", "PLUGIN_MARKETPLACE_NAME",
              "FIGURE_RENDERER_URL", "FIGURE_RENDERER_TOKEN", "FIGURE_DAILY_LIMIT", "RENDER_TOKEN"):
    os.environ.pop(_name, None)
os.environ.update(
    SECRET_KEY="test-secret-key-that-is-long-enough-123456",
    DATABASE_URL=TEST_DB,
    GOOGLE_CLIENT_ID="test-client",
    GOOGLE_CLIENT_SECRET="test-secret",
    ADMIN_EMAILS="Admin@Example.com",
    SECURE_COOKIES="0",
    PUBLIC_URL="http://localhost",
)

from app import create_app, db as dbmod  # noqa: E402
from app.migrate import alembic_config  # noqa: E402
from alembic import command  # noqa: E402


@pytest.fixture(scope="session")
def schema():
    cfg = alembic_config(TEST_DB)
    command.downgrade(cfg, "base")   # proves downgrade works
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
def _database(request):
    """Every test gets a migrated test database, except those marked nodb (they run without PostgreSQL)."""
    if request.node.get_closest_marker("nodb") is None:
        request.getfixturevalue("schema")


@pytest.fixture
def app():
    app = create_app()
    app.config["TESTING"] = True
    from app import auth
    auth.join_limiter.hits.clear()
    with dbmod.engine.begin() as c:
        c.execute(text("TRUNCATE invites, users, oauth_clients CASCADE"))
    yield app
    dbmod.engine.dispose()


class FakeGoogle:
    """Stands in for Google: authorize_access_token returns whatever `next` holds."""
    def __init__(self):
        self.next = None

    def authorize_redirect(self, redirect_uri, **kw):
        from flask import redirect
        self.redirect_uri = redirect_uri
        return redirect("https://accounts.google.com/o/oauth2/v2/auth?fake=1")

    def authorize_access_token(self):
        if isinstance(self.next, Exception):
            raise self.next
        return self.next


@pytest.fixture
def google(app, monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(app.extensions["pomodoro_oauth"], "google", fake, raising=False)
    from app import auth
    monkeypatch.setattr(auth, "google", lambda: fake)
    return fake


@pytest.fixture
def client(app):
    return app.test_client()


def csrf_from(html: str) -> str:
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m, "no csrf token on page"
    return m.group(1)


def google_user(sub="g-1", email="friend@uni.de", name="Friend Person", verified=True):
    return {"userinfo": {"sub": sub, "email": email, "name": name, "email_verified": verified}}


def sign_in(client, google, **kw):
    google.next = google_user(**kw)
    return client.get("/auth/google/callback")


@pytest.fixture
def make_user(app):
    """Create a user directly and return a test client signed in as them."""
    from app.db import SessionLocal
    from app.models import User

    def make(email="u@uni.de", tz="Europe/Berlin"):
        with SessionLocal() as s:
            u = User(google_sub="sub-" + email, email=email, name=email.split("@")[0], timezone=tz)
            s.add(u); s.commit()
            uid, epoch = str(u.id), u.session_epoch
        c = app.test_client()
        with c.session_transaction() as sess:
            sess["uid"], sess["epoch"] = uid, epoch
        page = c.get("/settings").get_data(as_text=True)
        m = re.search(r'name="csrf-token" content="([^"]+)"', page)
        c.csrf = m.group(1)
        c.uid = uid
        return c
    return make


def call(c, method, path, json=None, csrf=True):
    headers = {"X-CSRFToken": c.csrf} if csrf else {}
    return c.open(path, method=method, json=json, headers=headers)
