"""Browser tests: the real app (uvicorn) against the test database, driven by Chromium through Playwright.

Run: pytest -m e2e tests/e2e   (they are left out of a plain `pytest` run; see pyproject.toml)
Chromium: `python -m playwright install chromium`, or point PLAYWRIGHT_CHROMIUM_EXECUTABLE at an installed Chrome.
The app runs with DEV_LOGIN=1 on http://127.0.0.1, so no Google account is needed.
"""

import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest
from sqlalchemy import text

pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright  # noqa: E402

from tests.conftest import TEST_DB  # noqa: E402


def pytest_collection_modifyitems(items):
    for item in items:
        if "tests/e2e/" in str(item.fspath).replace(os.sep, "/"):
            item.add_marker(pytest.mark.e2e)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def server():
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "DATABASE_URL": TEST_DB, "PUBLIC_URL": base, "SECURE_COOKIES": "0", "DEV_LOGIN": "1",
           "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "", "PROXY_HOPS": "0",
           "SECRET_KEY": "e2e-secret-key-that-is-long-enough-1234567890", "ADMIN_EMAILS": "admin@example.com"}
    env.pop("FIGURE_RENDERER_URL", None)
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "--factory", "app.asgi:make_app", "--host", "127.0.0.1",
                             "--port", str(port)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            urllib.request.urlopen(base + "/healthz", timeout=1)
            break
        except OSError:
            if proc.poll() is not None:
                raise RuntimeError("the app didn't start:\n" + proc.stdout.read().decode(errors="replace"))
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("the app didn't answer within 30 s")
    yield base
    proc.terminate()
    proc.wait(10)


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        exe = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or None
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"] if exe else [])
        yield b
        b.close()


@pytest.fixture
def fresh_db():
    from app import db as dbmod
    from app import create_app
    create_app({"GOOGLE_CLIENT_ID": "x", "GOOGLE_CLIENT_SECRET": "y"})          # sets up the engine
    with dbmod.engine.begin() as c:
        c.execute(text("TRUNCATE invites, users, oauth_clients CASCADE"))


@pytest.fixture
def page(server, browser, fresh_db):
    ctx = browser.new_context(viewport={"width": 1200, "height": 900}, base_url=server)
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    yield pg
    ctx.close()
    assert not errors, f"JavaScript errors on the page: {errors}"


def sign_in(page, email="student@example.com"):
    page.goto("/auth/dev")
    page.fill("#email", email)
    page.click("button[type=submit]")
    page.wait_for_url("**/")
