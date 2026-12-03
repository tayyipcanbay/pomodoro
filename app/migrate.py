"""Bring the database schema up to date: `python -m app.migrate`.

Runs at container start. Two instances starting together can't both migrate:
migrations/env.py takes a transaction-level advisory lock first (works through
Neon's PgBouncer pooler, unlike a session-level lock).
"""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parent.parent


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["database_url"] = url
    return cfg


def upgrade(url: str, revision: str = "head") -> None:
    command.upgrade(alembic_config(url), revision)


if __name__ == "__main__":
    upgrade(os.environ["DATABASE_URL"])
    print("database is up to date")
