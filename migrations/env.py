import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import text

from app.db import make_engine
from app.models import Base

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

MIGRATION_LOCK = 7461001  # any fixed number; only migrations use it


def run():
    url = config.attributes.get("database_url") or os.environ["DATABASE_URL"]
    engine = make_engine(url)
    try:
        with engine.connect() as conn:
            context.configure(connection=conn, target_metadata=Base.metadata, compare_type=True)
            with context.begin_transaction():
                # Held until this transaction commits; a second instance waits here.
                conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": MIGRATION_LOCK})
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    raise SystemExit("offline migrations are not supported")
run()
