from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError

from src.ingestion.locations import prepare_locations
from src.storage.db import make_session_factory
from src.storage.models import locations
from src.storage.repositories.locations import PostgresLocationStore

pytestmark = pytest.mark.integration


@pytest.fixture
def location_store(postgres_store):
    _, engine, config = postgres_store
    command.upgrade(config, "head")
    return PostgresLocationStore(make_session_factory(engine)), engine, config


def test_repeat_update_and_filter_keep_identity(location_store, make_locator_snapshot):
    store, engine, _ = location_store
    path, meta = make_locator_snapshot()
    records = prepare_locations(path, meta).records
    assert store.write_many(records).inserted == 1
    with engine.connect() as conn:
        first_id = conn.execute(select(locations.c.id)).scalar_one()
    assert store.write_many(records).unchanged == 1
    updated = records[0].model_copy(update={"name": "Updated fixture", "content_hash": "f" * 64})
    assert store.write_many([updated]).updated == 1
    with engine.connect() as conn:
        row = (
            conn.execute(select(locations).where(locations.c.type_codes.overlap(["2471", "2473"])))
            .mappings()
            .one()
        )
        assert row["id"] == first_id and row["name"] == "Updated fixture"
        assert row["hotline"] == "0900000000"


def test_older_snapshot_does_not_overwrite(location_store, make_locator_snapshot):
    store, engine, _ = location_store
    old_path, old_meta = make_locator_snapshot()
    new_path, new_meta = make_locator_snapshot(retrieved_at="2026-11-07T09:00:00+07:00")
    newer = prepare_locations(new_path, new_meta).records
    store.write_many(newer)
    older = prepare_locations(old_path, old_meta).records
    assert store.write_many(older).stale == 1
    with engine.connect() as conn:
        assert conn.execute(select(locations.c.retrieved_at)).scalar_one() == newer[0].retrieved_at


def test_failure_in_second_batch_rolls_back_first_batch(location_store, make_locator_snapshot):
    store, engine, _ = location_store
    path, meta = make_locator_snapshot()
    record = prepare_locations(path, meta).records[0]
    store.write_many([record])
    batch = [record.model_copy(update={"entity_id": f"batch-{index}"}) for index in range(501)]
    batch[-1] = batch[-1].model_copy(update={"latitude": None})
    with pytest.raises(IntegrityError):
        store.write_many(batch)
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(locations)).scalar_one() == 1


def test_concurrent_imports_do_not_duplicate(location_store, make_locator_snapshot):
    store, engine, _ = location_store
    path, meta = make_locator_snapshot()
    records = prepare_locations(path, meta).records
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: store.write_many(records), range(2)))
    assert sum(result.inserted for result in results) == 1
    assert sum(result.unchanged for result in results) == 1
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(locations)).scalar_one() == 1


def test_location_migration_down_up_preserves_other_tables(location_store):
    _, engine, config = location_store
    with engine.connect() as conn:
        schema = conn.exec_driver_sql("select current_schema()").scalar_one()
    command.downgrade(config, "0002")
    assert "locations" not in inspect(engine).get_table_names(schema=schema)
    assert "documents" in inspect(engine).get_table_names(schema=schema)
    command.upgrade(config, "head")
    assert "locations" in inspect(engine).get_table_names(schema=schema)
