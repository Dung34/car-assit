"""Exercise both deployed migration branches and a fresh database in local schemas."""

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from src.storage.db import make_engine, schema_error

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    "starting_revision",
    [None, "0022_hnsw_embeddings", "w04_trace_reader", "0017_maintenance_staging"],
)
def test_unified_head_from_each_branch(starting_revision, monkeypatch):
    app_dir = Path(__file__).resolve().parents[2]
    url = os.environ.get("TEST_DATABASE_URL") or dotenv_values(app_dir / ".env").get(
        "TEST_DATABASE_URL"
    )
    if not url:
        pytest.skip("Set TEST_DATABASE_URL (env or .env) to run PostgreSQL integration tests")
    parsed = make_url(url)
    assert parsed.host in {"localhost", "127.0.0.1"}
    schema = "merge_test_" + uuid.uuid4().hex
    admin = make_engine(url)
    engine = None
    try:
        with admin.begin() as connection:
            connection.execute(CreateSchema(schema))
        isolated = parsed.update_query_dict({"options": f"-csearch_path={schema},public"})
        isolated_url = isolated.render_as_string(hide_password=False)
        engine = make_engine(isolated_url)
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT current_schema()").scalar() == schema
        monkeypatch.setenv("DATABASE_URL", isolated_url)
        config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
        if starting_revision:
            command.upgrade(config, starting_revision)
        if starting_revision == "w04_trace_reader":
            with engine.begin() as connection:
                connection.exec_driver_sql(
                    "INSERT INTO conversations (conversation_id, owner_token_digest) "
                    "VALUES ('existing-history', decode(repeat('00', 32), 'hex'))"
                )
        command.upgrade(config, "head")
        # A second upgrade must be a no-op, preserving existing data and indexes.
        command.upgrade(config, "head")
        assert schema_error(engine) is None
        with engine.connect() as connection:
            current = connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
            assert current == ScriptDirectory.from_config(config).get_current_head()
            for name in (
                "chunk_sets",
                "conversations",
                "conversation_profile_json",
                "ix_traces_at_id",
                "ix_traces_session_at_id",
            ):
                assert connection.exec_driver_sql("SELECT to_regclass(%s)", (name,)).scalar()
            if starting_revision == "w04_trace_reader":
                assert (
                    connection.exec_driver_sql(
                        "SELECT count(*) FROM conversations "
                        "WHERE conversation_id='existing-history'"
                    ).scalar()
                    == 1
                )
    finally:
        if engine is not None:
            engine.dispose()
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        admin.dispose()
