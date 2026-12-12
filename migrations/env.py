"""Alembic uses DATABASE_URL from the environment or a local .env file."""

import os
from pathlib import Path

from alembic import context
from dotenv import dotenv_values

from src.storage.db import make_engine
from src.storage.models import metadata

app_dir = Path(__file__).resolve().parents[1]
database_url = os.environ.get("DATABASE_URL") or dotenv_values(app_dir / ".env").get("DATABASE_URL")
if not database_url:
    raise ValueError("Set DATABASE_URL or add it to .env")

if context.is_offline_mode():
    context.configure(url=database_url, target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = make_engine(database_url)
    try:
        with engine.connect() as connection:
            version_schema = connection.exec_driver_sql("SELECT current_schema()").scalar_one()
            connection.commit()
            context.configure(
                connection=connection,
                target_metadata=metadata,
                version_table_schema=version_schema,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
