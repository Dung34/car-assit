"""Synthetic policy rows only, in disposable PostgreSQL schemas; no paid provider calls."""

from datetime import date
from types import SimpleNamespace

import pytest
import yaml
from alembic import command
from sqlalchemy import func, inspect, select, update
from sqlalchemy.exc import IntegrityError

from src.core.config import Settings
from src.domain.catalog import name_key
from src.domain.documents import SearchFilter
from src.domain.registry import Registry, VehicleModel
from src.domain.sources import official_uri
from src.domain.structured import FACT_MODELS, ReviewedBundle
from src.domain.tools import ToolFailure
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.locations import prepare_locations
from src.ingestion.pipeline import IngestionPipeline
from src.retrieval.bm25 import BM25Index, BM25Retriever
from src.storage import tool_models as tm
from src.storage.models import chunks, documents
from src.storage.repositories.facts import FactStore, digest
from src.storage.repositories.locations import PostgresLocationStore
from src.storage.repositories.registry import RegistryStore
from src.storage.repositories.snapshots import SnapshotStore
from src.storage.repositories.traces import TraceStore
from src.tools.runtime import ToolRuntime
from tests.unit.tool_fixtures import dataset

pytestmark = pytest.mark.integration


def snapshot_members(sessions, snapshot_id: str) -> dict[str, dict]:
    """doc_id → bộ chunk và batch dữ kiện snapshot ghim (đọc thẳng bảng snapshot_documents)."""
    with sessions() as session:
        rows = session.execute(
            select(tm.snapshot_documents).where(tm.snapshot_documents.c.snapshot_id == snapshot_id)
        ).mappings()
        return {r["doc_id"]: {"set_key": r["set_key"], "batch_id": r["batch_id"]} for r in rows}


class _Bm25Live:
    """Retriever đang phục vụ cho search_docs trong test: BM25 trên chunk đã ingest."""

    def __init__(self, store):
        self.documents = {d.doc_id: d.model_dump(mode="json") for d in store.list_documents()}
        index = BM25Index()
        index.rebuild(store.list_chunks())
        self._retriever = BM25Retriever(index, self.documents)

    def __getitem__(self, method):
        return self._retriever

    def at(self, snapshot_id):
        return self


@pytest.fixture
def tool_db(postgres_store, markdown_file, make_document, tmp_path):
    documents, engine, config = postgres_store
    doc = make_document(
        markdown_file,
        doc_id="fx-source",
        model="VF 9",
        source_uri="https://vinfastauto.com/fixture-test-only",
        effective_date=date(2020, 1, 1),
    )
    chunker = FixedSizeChunker()
    IngestionPipeline(documents, chunker).ingest(markdown_file, doc)
    fixture = dataset()
    values = {
        kind: [
            {key: value for key, value in row.items() if key in model.model_fields}
            for row in fixture.facts.get(kind, [])
        ]
        for kind, model in FACT_MODELS.items()
    }
    bundle = ReviewedBundle(
        doc_id=doc.doc_id,
        checksum_sha256=doc.checksum_sha256,
        doc_family="fx-family",
        reviewed_by="fixture-reviewer",
        extractor_version="fixture-v1",
        **values,
    )
    facts = FactStore(documents.sessions)
    snapshots = SnapshotStore(documents.sessions)
    # Danh mục xe của DB (nguồn cho mọi lần tạo snapshot qua admin/CLI)
    RegistryStore(documents.sessions).apply(
        Registry(
            vehicles=[
                VehicleModel(
                    model_key=name_key(row["model"]),
                    name=row["model"],
                    group=row["group"],
                    aliases=row["aliases"],
                )
                for row in fixture.catalog
            ]
        )
    )
    batch_id = facts.import_bundle(bundle)
    snapshot_id = snapshots.create_snapshot(
        fixture.catalog, digest(fixture.catalog), chunker.config_hash(), None
    )
    snapshots.activate(snapshot_id, "admin:fixture", "Integration test only")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    runtime = ToolRuntime(
        Settings(_env_file=None, data_dir=data_dir), documents.sessions, live=_Bm25Live(documents)
    )
    return SimpleNamespace(
        documents=documents,
        doc=doc,
        facts=facts,
        snapshots=snapshots,
        traces=TraceStore(documents.sessions),
        runtime=runtime,
        bundle=bundle,
        batch_id=batch_id,
        snapshot_id=snapshot_id,
        engine=engine,
        config=config,
        chunker=chunker,
        catalog=fixture.catalog,
    )


def test_migration_head_down_up_preserves_ingested_sources(tool_db):
    db = tool_db
    command.downgrade(db.config, "locations_v1")
    with db.engine.connect() as conn:
        schema = conn.exec_driver_sql("select current_schema()").scalar_one()
    tables = inspect(db.engine).get_table_names(schema=schema)
    assert "fact_batches" not in tables and "documents" in tables
    command.upgrade(db.config, "head")
    assert "review_revisions" in inspect(db.engine).get_table_names(schema=schema)
    assert db.facts.import_bundle(db.bundle)


def test_import_is_atomic_idempotent_and_source_validated(tool_db):
    db = tool_db
    assert db.facts.import_bundle(db.bundle) == db.batch_id
    with db.facts.sessions() as session:
        assert session.scalar(select(func.count()).select_from(tm.fact_batches)) == 1
        assert session.scalar(select(tm.specs.c.value_num)) == 500
    with pytest.raises(ValueError, match="checksum"):
        db.facts.import_bundle(db.bundle.model_copy(update={"checksum_sha256": "0" * 64}))
    assert not official_uri("https://vinfastauto.com.evil.test/doc")
    assert not official_uri("http://vinfastauto.com/doc")
    assert not official_uri("https://user:pass@vinfastauto.com/doc")
    assert official_uri("https://vanban.chinhphu.gov.vn/doc", government=True)


def test_snapshot_freezes_facts_chunks_catalog_and_supports_rollback(tool_db):
    db = tool_db
    queries = db.runtime.queries
    keys = [db.bundle.prices[0].version_key]
    before = (
        queries.prices(db.snapshot_id, keys),
        snapshot_members(db.facts.sessions, db.snapshot_id),
    )
    price = db.bundle.prices[0].model_copy(update={"list_price_vnd": 200_000_000})
    revised = db.bundle.model_copy(update={"prices": [price], "extractor_version": "fixture-v2"})
    db.facts.import_bundle(revised)
    # Ingest lại với nội dung khác: bộ chunk mới, bộ cũ giữ nguyên cho snapshot cũ (docs/DATA.md)
    served = db.documents.list_chunks(db.doc.doc_id)
    changed = [c.model_copy(update={"text": "Nội dung mới ở bộ chunk mới"}) for c in served]
    assert db.documents.write(db.doc, changed).status == "rechunked"
    catalog = db.catalog + [{"model": "Fixture Extra", "group": "SUV", "aliases": []}]
    sid = db.snapshots.create_snapshot(catalog, digest(catalog), db.chunker.config_hash(), None)
    assert queries.snapshot()["snapshot_id"] == db.snapshot_id
    db.snapshots.activate(sid, "admin:fixture", "Test version 2")
    assert queries.prices(sid, keys)[0]["list_price_vnd"] == 200_000_000
    assert queries.snapshot()["catalog"] == catalog
    # Snapshot cũ vẫn ghim batch dữ kiện và bộ chunk cũ
    assert (
        queries.prices(db.snapshot_id, keys),
        snapshot_members(db.facts.sessions, db.snapshot_id),
    ) == before
    db.snapshots.activate(db.snapshot_id, "admin:fixture", "Test rollback")
    assert queries.snapshot()["snapshot_id"] == db.snapshot_id
    with db.facts.sessions() as session:
        assert "rollback" in session.scalars(select(tm.audit_log.c.action)).all()


def test_activation_rejects_missing_vectors_and_synthetic(tool_db):
    db = tool_db
    vector_sid = db.snapshots.create_snapshot(
        db.catalog, digest(db.catalog), db.chunker.config_hash(), "fixture-model"
    )
    with pytest.raises(ValueError, match="vector"):
        db.snapshots.activate(vector_sid, "admin:fixture", "Incomplete vectors")
    synthetic = db.bundle.model_copy(
        update={"source_tier": "synthetic", "extractor_version": "fixture-synthetic"}
    )
    with pytest.raises(ValueError, match="synthetic"):
        db.facts.import_bundle(synthetic)
    db.facts.import_bundle(synthetic, allow_synthetic=True)
    sid = db.snapshots.create_snapshot(
        db.catalog, digest(db.catalog), db.chunker.config_hash(), None
    )
    with pytest.raises(ToolFailure, match="synthetic"):
        db.snapshots.activate(sid, "admin:fixture", "Must fail")
    assert db.runtime.queries.snapshot()["snapshot_id"] == db.snapshot_id


def test_database_rejects_invalid_fee_and_spec_values(tool_db):
    db = tool_db
    base = dict(
        row_id="invalid",
        batch_id=db.batch_id,
        doc_id=db.bundle.doc_id,
        source_locator="fixture",
        source_quote="fixture",
        from_image=False,
    )
    with pytest.raises(IntegrityError), db.facts.sessions.begin() as session:
        session.execute(
            tm.fee_rules.insert().values(
                **base,
                fee_type="plate_fee",
                region="*",
                vehicle_class="electric_car",
                calc="rate_of_price",
                rate=None,
                amount_vnd=None,
                valid_from=date(2020, 1, 1),
                condition="",
            )
        )
    with pytest.raises(IntegrityError), db.facts.sessions.begin() as session:
        session.execute(
            tm.specs.insert().values(
                **base,
                model="VF 9",
                attribute="range_km",
                raw_value="500",
                value_num=500,
                value_text="double value",
            )
        )


def test_all_tools_run_against_published_data(tool_db, make_locator_snapshot):
    db = tool_db
    path, meta = make_locator_snapshot(
        rows=[
            {
                "entity_id": "fx-hanoi",
                "province_id": "fixture-hanoi",
                "name": "Xưởng giả lập Hà Nội",
                "address": "Hà Nội",
                "lat": "21.02",
                "lng": "105.84",
                "multiple_type": ["2473"],
            }
        ]
    )
    PostgresLocationStore(db.facts.sessions).write_many(prepare_locations(path, meta).records)
    ctx = db.runtime.context(question="Thông tin VF 9", method="bm25")
    ctx.as_of = date(2026, 11, 9)
    calls = [
        ("filter_vehicles", {}),
        (
            "get_vehicle_info",
            {"vehicles": [{"model": "VF 9", "version": "vf9eco"}], "include": ["prices", "specs"]},
        ),
        (
            "estimate_on_road_cost",
            {"model": "VF 9", "version": "vf9eco", "province": "hanoi"},
        ),
        (
            "estimate_installment",
            {
                "model": "VF 9",
                "version": "vf9eco",
                "down_payment_percent": 20,
                "term_months": 12,
                "annual_interest_rate_percent": 9,
            },
        ),
        ("maintenance_schedule", {"model": "VF9", "odometer_km": 1000, "months_in_use": 1}),
        ("find_location", {"kinds": ["workshop"], "vehicle_segment": "car", "area": "Hà Nội"}),
        ("search_docs", {"query": "áp suất lốp"}),
    ]
    assert len(db.runtime.registry.schemas()) == 7
    for name, args in calls:
        result = db.runtime.registry.call(name, args, ctx)
        assert result.status == "ok", (name, result)
        assert result.sources, name
    cost = db.runtime.registry.call("estimate_on_road_cost", calls[2][1], ctx)
    assert cost.result["complete"] is False
    assert cost.result["not_included"]


def test_vehicle_facts_and_search_respect_outer_document_scope(tool_db):
    db = tool_db
    ctx = db.runtime.context(method="bm25", filters=SearchFilter(doc_ids=["not-in-snapshot"]))
    prices = db.runtime.registry.call("filter_vehicles", {}, ctx)
    assert prices.status == "no_data" and prices.sources == []
    search = db.runtime.registry.call("search_docs", {"query": "áp suất"}, ctx)
    assert search.status == "no_data"


def test_fee_source_must_be_government_and_cannot_supply_vehicle_facts(tool_db):
    db = tool_db
    from src.domain.structured import FeeRule

    fee = FeeRule(
        source_locator="Điều 1 giả lập",
        source_quote="Giá trị kiểm thử",
        fee_type="plate_fee",
        vehicle_class="electric_car",
        calc="fixed_vnd",
        amount_vnd=1000,
        valid_from=date(2020, 1, 1),
    )
    payload = db.bundle.model_dump(mode="python")
    payload.update({kind: [] for kind in FACT_MODELS})
    bundle = ReviewedBundle.model_validate(payload | {"fee_rules": [fee]})
    with pytest.raises(ValueError, match="nhà nước"):
        db.facts.import_bundle(bundle)
    with db.facts.sessions.begin() as session:
        session.execute(
            update(documents).values(source_uri="https://vanban.chinhphu.gov.vn/fixture-only")
        )
    assert db.facts.import_bundle(bundle)
    with pytest.raises(ValueError, match="chính hãng"):
        db.facts.import_bundle(
            bundle.model_copy(update={"vehicle_versions": db.bundle.vehicle_versions})
        )


def test_cli_import_and_snapshot_can_be_run_without_llm(tool_db, tmp_path, monkeypatch, capsys):
    from scripts.tool_data import main

    db = tool_db
    config_path = tmp_path / "config.yaml"
    config_path.write_text("ingestion: {chunker: fixed, figures: {enabled: false}}")
    settings = db.runtime.settings.model_copy(
        update={
            "database_url": db.engine.url.render_as_string(hide_password=False),
            "config_path": config_path,
        }
    )
    monkeypatch.setattr("scripts.tool_data.get_settings", lambda: settings)
    path = tmp_path / "reviewed.yaml"
    path.write_text(yaml.safe_dump(db.bundle.model_dump(mode="json")))
    assert (
        main(
            [
                "import",
                "--bundle",
                str(path),
                "--reviewed-by",
                "fixture-reviewer",
                "--snapshot",
                "--activate",
                "--bm25-only",
                "--reason",
                "Fixture CLI",
            ]
        )
        == 0
    )
    assert "tool-snap-" in capsys.readouterr().out


def test_fee_regulation_registers_without_chunks_and_joins_snapshot(tool_db):
    from datetime import UTC, datetime

    from src.domain.documents import Document
    from src.domain.structured import FeeRule

    source = Document(
        doc_id="fx-fee-regulation",
        title="Thông tư lệ phí (fixture)",
        source_uri="https://congbaocdn.chinhphu.vn/fixture-test-only.pdf",
        format="pdf",
        doc_type="fee_regulation",
        checksum_sha256="b" * 64,
        retrieved_at=datetime(2026, 11, 18, tzinfo=UTC),
    )
    assert tool_db.facts.register_tool_source(source) is True
    assert tool_db.facts.register_tool_source(source) is False  # idempotent
    with pytest.raises(ValueError, match="checksum"):
        tool_db.facts.register_tool_source(source.model_copy(update={"checksum_sha256": "c" * 64}))
    with pytest.raises(ValueError, match="fee_regulation"):
        tool_db.facts.register_tool_source(
            source.model_copy(update={"doc_id": "fx-other", "doc_type": "manual"})
        )
    rule = FeeRule(
        source_locator=f"{source.source_uri}#page=1",
        source_quote="fixture",
        fee_type="plate_fee",
        vehicle_class="passenger_lt6",
        calc="fixed_vnd",
        amount_vnd=140_000,
        valid_from=date(2026, 1, 1),
    )
    tool_db.facts.import_bundle(
        ReviewedBundle(
            doc_id=source.doc_id,
            checksum_sha256=source.checksum_sha256,
            doc_family=source.doc_id,
            reviewed_by="fixture-reviewer",
            extractor_version="fixture-fee-v1",
            fee_rules=[rule],
        )
    )
    with tool_db.engine.connect() as connection:
        assert (
            connection.execute(
                select(func.count()).select_from(chunks).where(chunks.c.doc_id == source.doc_id)
            ).scalar_one()
            == 0
        )

    # Không có chunk nhưng vẫn vào snapshot, vì chỉ cấp dữ liệu cho tool.
    snapshot_id = tool_db.snapshots.create_snapshot(
        tool_db.catalog, digest(tool_db.catalog), tool_db.chunker.config_hash(), None
    )
    with tool_db.engine.connect() as connection:
        pinned = connection.execute(
            select(tm.snapshot_documents.c.doc_id).where(
                tm.snapshot_documents.c.snapshot_id == snapshot_id
            )
        ).scalars()
        assert source.doc_id in set(pinned)


def test_active_snapshot_pins_served_chunk_set_until_next_release(tool_db):
    db = tool_db
    old = db.documents.list_chunks(db.doc.doc_id)
    changed = [c.model_copy(update={"text": "Nội dung đã xử lý lại"}) for c in old]
    assert db.documents.write(db.doc, changed).status == "rechunked"
    # Chưa phát hành: vẫn phục vụ bộ mà snapshot active ghim
    assert db.documents.list_chunks(db.doc.doc_id) == old
    sid = db.snapshots.create_snapshot(
        db.catalog, digest(db.catalog), db.chunker.config_hash(), None
    )
    db.snapshots.activate(sid, "admin:fixture", "Phát hành bộ chunk mới")
    assert [c.text for c in db.documents.list_chunks(db.doc.doc_id)] == [c.text for c in changed]
    db.snapshots.activate(db.snapshot_id, "admin:fixture", "Rollback")
    assert db.documents.list_chunks(db.doc.doc_id) == old
