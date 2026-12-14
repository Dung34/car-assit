"""Alembic uses DATABASE_URL from the environment or a local .env file."""

from pathlib import Path

from alembic import context

from src.core.config import Settings
from src.storage import tool_models  # noqa: F401 -- register tool tables for autogenerate
from src.storage.db import make_engine
from src.storage.models import metadata

app_dir = Path(__file__).resolve().parents[1]
database_url = Settings(_env_file=app_dir / ".env").database_url
if not database_url:
    raise ValueError("Configure DATABASE_URL or DB_TARGET with its database URL")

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
