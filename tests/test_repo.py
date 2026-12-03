"""The repository itself: docs link to files that exist, the secret scanner catches secrets, settings examples
and the Makefile stay in step with the code. No database needed."""

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.nodb

ROOT = Path(__file__).resolve().parent.parent
DOCS = [p for p in ROOT.rglob("*.md") if not any(part in {".venv", "node_modules", ".git", ".pytest_cache"} for part in p.parts)]


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_in_docs_exist(doc):
    text = re.sub(r"```.*?```", "", doc.read_text(encoding="utf-8"), flags=re.S)       # not inside code blocks
    for target in re.findall(r"\]\((?!https?://|mailto:|#)([^)\s#]+)", text):
        assert (doc.parent / target).exists(), f"{doc.relative_to(ROOT)}: broken link {target}"


def _scanner():
    spec = importlib.util.spec_from_file_location("check_secrets", ROOT / "scripts" / "check_secrets.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("line", [
    "GOOGLE_CLIENT_SECRET=GOCSPX-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3",
    "-----BEGIN " + "PRIVATE KEY-----",
    "DATABASE_URL=postgresql://neondb_owner:" + "npg_s3cr3tPassw0rd@ep-x-pooler.eu-central-1.aws.neon.tech/neondb",
    "token = 'ghp_" + "A" * 36 + "'",
    "Authorization: Bearer pat_" + "x" * 43,
])
def test_secret_scanner_catches(line):
    assert any(rx.search(line) for rx in _scanner().PATTERNS.values()), line


@pytest.mark.parametrize("line", [
    "DATABASE_URL=postgresql://pomodoro:pomodoro@localhost:5432/pomodoro",
    "GOOGLE_CLIENT_SECRET=",
    "SECRET_KEY=replace-me",
])
def test_secret_scanner_lets_examples_through(line):
    assert not any(rx.search(line) for rx in _scanner().PATTERNS.values()), line


def test_the_repository_has_no_secrets():
    r = subprocess.run(["python3", str(ROOT / "scripts" / "check_secrets.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_every_setting_the_app_reads_is_documented():
    code = "\n".join(p.read_text() for p in (ROOT / "app").rglob("*.py"))
    read = set(re.findall(r'env(?:iron)?\.get\("([A-Z_]+)"', code))
    example = (ROOT / ".env.example").read_text()
    docs = (ROOT / "docs" / "self-hosting.md").read_text()
    missing = sorted(k for k in read if k not in example or f"`{k}`" not in docs)
    assert not missing, f"settings missing from .env.example or docs/self-hosting.md: {missing}"


def test_make_help_lists_the_documented_tasks():
    makefile = (ROOT / "Makefile").read_text()
    for task in ("setup", "env", "db", "dev", "renderer", "test", "e2e", "skills", "lint", "security", "check", "lock"):
        assert re.search(rf"^{task}:.*## ", makefile, re.M), task


@pytest.mark.nodb
def test_with_env_reads_env_files_like_compose(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("with_env", ROOT / "scripts" / "with_env.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    f = tmp_path / ".env"
    f.write_text("# comment\n\nA=1\nB='two words'\nexport C=x=y\nD=\n")
    assert mod.read(str(f)) == {"A": "1", "B": "two words", "C": "x=y", "D": ""}


@pytest.mark.nodb
def test_make_never_prints_or_passes_env_values():
    text = (ROOT / "Makefile").read_text()
    assert "include .env" not in text and "export $(" not in text      # only scripts/with_env.py reads .env


def test_no_route_ends_in_z(app):
    """Cloud Run keeps some paths ending in "z" (such as /healthz) for itself; they never reach the app."""
    bad = [r.rule for r in app.url_map.iter_rules() if r.rule.rstrip("/").endswith("z")]
    assert not bad, bad
