"""PostgreSQL tests opt in through TEST_DATABASE_URL (env or .env) and use a disposable schema."""

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from src.storage.db import make_engine, make_session_factory
from src.storage.repositories.documents import PostgresDocumentStore
from src.storage.repositories.snapshots import SnapshotStore


@pytest.fixture
def publish(postgres_store):
    """Tạo snapshot ghim bộ chunk của `chunk_config_hash`; `activate` thì kích hoạt luôn;
    `catalog`: danh mục xe chép vào snapshot (mặc định rỗng)."""
    snapshots = SnapshotStore(postgres_store[0].sessions)

    def run(chunk_config_hash: str, *, activate: bool = True, catalog=()) -> str:
        snapshot_id = snapshots.create_snapshot(
            list(catalog), "test-catalog", chunk_config_hash, None
        )
        if activate:
            snapshots.activate(snapshot_id, "admin:test", "test")
        return snapshot_id

    return run


@pytest.fixture
def postgres_store(monkeypatch):
    app_dir = Path(__file__).resolve().parents[2]
    database_url = os.environ.get("TEST_DATABASE_URL") or dotenv_values(app_dir / ".env").get(
        "TEST_DATABASE_URL"
    )
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL (env or .env) to run PostgreSQL integration tests")
    schema = f"ingestion_test_{uuid.uuid4().hex}"
    admin = make_engine(database_url)
    engine = None
    try:
        with admin.begin() as connection:
            connection.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
            connection.execute(CreateSchema(schema))
        url = make_url(database_url).update_query_dict(
            {"options": f"-csearch_path={schema},public"}
        )
        test_url = url.render_as_string(hide_password=False)
        engine = make_engine(test_url)
        # Chặn trước alembic: pooler bỏ qua search_path thì downgrade sẽ xóa bảng ở public.
        with engine.connect() as connection:
            current = connection.exec_driver_sql("SELECT current_schema()").scalar()
        if current != schema:
            pytest.fail(
                f"search_path không áp dụng (current_schema={current!r}, cần {schema!r}); "
                "TEST_DATABASE_URL phải trỏ Postgres local, không dùng Supabase pooler"
            )
        monkeypatch.setenv("DATABASE_URL", test_url)
        config = Config(str(app_dir / "alembic.ini"))
        command.upgrade(config, "head")
        yield PostgresDocumentStore(make_session_factory(engine)), engine, config
    finally:
        if engine is not None:
            engine.dispose()
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        admin.dispose()
