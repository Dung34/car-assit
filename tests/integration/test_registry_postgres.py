"""Danh mục xe/family/phiên bản: upsert theo doc_id cũ, alias, và chỉ bản approved được phục vụ."""

import pytest
from sqlalchemy import select

from src.domain.registry import DocumentVersion, Family, Registry, VehicleModel
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.parsers.markdown import MarkdownParser
from src.storage import tool_models as tm
from src.storage.db import make_session_factory
from src.storage.models import (
    document_aliases,
    document_vehicles,
    documents,
    validity_periods,
    vehicle_model_years,
)
from src.storage.repositories.registry import RegistryStore
from src.storage.repositories.snapshots import SnapshotStore

pytestmark = pytest.mark.integration


def snapshot_members(sessions, snapshot_id: str) -> dict[str, dict]:
    """doc_id → bộ chunk và batch dữ kiện snapshot ghim (đọc thẳng bảng snapshot_documents)."""
    with sessions() as session:
        rows = session.execute(
            select(tm.snapshot_documents).where(tm.snapshot_documents.c.snapshot_id == snapshot_id)
        ).mappings()
        return {r["doc_id"]: {"set_key": r["set_key"], "batch_id": r["batch_id"]} for r in rows}


VF3 = VehicleModel(model_key="vf3", name="VF 3", group="MINICAR", model_years=[2025, 2026])
MANUALS = Family(doc_family="vf3-owner-manual-vi", doc_type="manual", title="HDSD", scope="vehicle")


def ingest(store, tmp_path, make_document, doc_id, *, chunker=None):
    path = tmp_path / f"{doc_id}.md"
    path.write_text(f"# {doc_id}\nNội dung {doc_id}.", encoding="utf-8")
    doc = make_document(path, doc_id=doc_id)
    chunker = chunker or FixedSizeChunker()
    store.write(doc, chunker.chunk(MarkdownParser().parse(path, doc)))
    return doc


def as_version(doc, doc_id, **fields):
    return DocumentVersion(
        doc_id=doc_id,
        title=doc.title,
        source_uri=doc.source_uri,
        format=doc.format,
        checksum_sha256=doc.checksum_sha256,
        retrieved_at=doc.retrieved_at,
        applies_to=[{"model": "vf3", "from_year": 2026, "to_year": 2026}],
        **fields,
    )


def test_apply_updates_legacy_rows_registers_drafts_and_serves_only_approved(
    postgres_store, publish, tmp_path, make_document
):
    store, engine, _ = postgres_store
    registry_store = RegistryStore(make_session_factory(engine))
    served = ingest(store, tmp_path, make_document, "vinfast-vf3-2026-manual-vi")
    retired = ingest(store, tmp_path, make_document, "vinfast-vf3-2025-manual-vi")
    draft = DocumentVersion(
        doc_id="vf3-owner-manual-vi--my2024",
        legacy_ids=["vf3-2024-abcdef12"],
        title="HDSD VF 3 2024",
        source_uri="https://om.vinfastauto.com/x",
        format="html",
        checksum_sha256="c" * 64,
        retrieved_at="2026-11-06T10:00:00+07:00",
        applies_to=[{"model": "vf3", "from_year": 2024, "to_year": 2024}],
    )
    registry = Registry(
        vehicles=[VF3],
        families=[MANUALS],
        documents=[
            as_version(
                served,
                "vf3-owner-manual-vi--my2026",
                legacy_ids=["vinfast-vf3-2026-manual-vi"],
                status="approved",
                effective_date_note="nguồn không ghi",
            ),
            as_version(
                retired,
                "vf3-owner-manual-vi--my2025",
                legacy_ids=["vinfast-vf3-2025-manual-vi"],
                status="retired",
            ),
            draft,
        ],
    )

    counts = registry_store.apply(registry)
    assert (counts["inserted"], counts["updated"], counts["aliases"]) == (1, 2, 1)
    # Chạy lại không tạo trùng
    assert registry_store.apply(registry)["inserted"] == 0

    with engine.connect() as conn:
        rows = {
            r.doc_id: r
            for r in conn.execute(
                select(documents.c.doc_id, documents.c.doc_family, documents.c.status)
            )
        }
        assert rows["vinfast-vf3-2026-manual-vi"].doc_family == "vf3-owner-manual-vi"
        assert rows["vinfast-vf3-2025-manual-vi"].status == "retired"
        assert rows["vf3-owner-manual-vi--my2024"].status == "draft"
        assert conn.execute(select(document_aliases.c.old_doc_id)).scalars().all() == [
            "vf3-2024-abcdef12"
        ]
        assert conn.execute(
            select(vehicle_model_years.c.model_year).order_by(vehicle_model_years.c.model_year)
        ).scalars().all() == [2025, 2026]
        assert conn.execute(select(document_vehicles.c.doc_id)).scalars().all()

    snapshot_id = publish(FixedSizeChunker().config_hash(), activate=False)
    documents_served, chunks, _ = SnapshotStore(store.sessions).contents(snapshot_id)
    assert [d.doc_id for d in documents_served] == ["vinfast-vf3-2026-manual-vi"]
    assert {c.doc_id for c in chunks} == {"vinfast-vf3-2026-manual-vi"}
    overview = {r["doc_id"]: r for r in registry_store.overview()}
    assert overview["vinfast-vf3-2026-manual-vi"]["num_chunks"] > 0
    assert overview["vf3-owner-manual-vi--my2024"]["num_chunks"] == 0


def test_release_prefers_the_requested_chunk_config_and_falls_back_to_existing_sets(
    postgres_store, publish, tmp_path, make_document
):
    store, _, _ = postgres_store
    old_config = FixedSizeChunker()
    new_config = FixedSizeChunker(chunk_size=500)
    first_id = "vf3-owner-manual-vi--my2025"
    second_id = "vf3-owner-manual-vi--my2026"
    registry = RegistryStore(store.sessions)
    registry.apply(
        Registry(
            vehicles=[VF3],
            families=[MANUALS],
            documents=[
                as_version(
                    ingest(store, tmp_path, make_document, doc_id), doc_id, status="approved"
                )
                for doc_id in (first_id, second_id)
            ],
        )
    )
    snapshots = SnapshotStore(store.sessions)
    original = publish(old_config.config_hash())
    assert set(snapshot_members(store.sessions, original)) == {first_id, second_id}

    # Chỉ bản thứ hai chạy lại theo config mới: snapshot trộn config
    ingest(store, tmp_path, make_document, second_id, chunker=new_config)
    mixed = publish(new_config.config_hash())
    assert snapshots.active_id() == mixed != original
    members = snapshot_members(store.sessions, mixed)
    assert members[first_id]["set_key"] == old_config.config_hash()
    assert members[second_id]["set_key"] == new_config.config_hash()

    ingest(store, tmp_path, make_document, first_id, chunker=new_config)
    released = publish(new_config.config_hash())
    members = snapshot_members(store.sessions, released)
    assert set(members) == {first_id, second_id}
    assert all(row["set_key"] == new_config.config_hash() for row in members.values())


def test_apply_rejects_changed_bytes_for_an_existing_version(
    postgres_store, tmp_path, make_document
):
    store, engine, _ = postgres_store
    doc = ingest(store, tmp_path, make_document, "vinfast-vf3-2026-manual-vi")
    changed = as_version(
        doc.model_copy(update={"checksum_sha256": "d" * 64}),
        "vf3-owner-manual-vi--my2026",
        legacy_ids=["vinfast-vf3-2026-manual-vi"],
    )
    registry = Registry(vehicles=[VF3], families=[MANUALS], documents=[changed])
    with pytest.raises(ValueError, match="cần phiên bản mới"):
        RegistryStore(make_session_factory(engine)).apply(registry)
    with engine.connect() as conn:
        assert conn.execute(select(documents.c.doc_family)).scalar_one() is None


def test_validity_periods_replace_and_require_matching_source(
    postgres_store, tmp_path, make_document
):
    store, engine, _ = postgres_store
    registry_store = RegistryStore(make_session_factory(engine))
    doc = ingest(store, tmp_path, make_document, "vf3-owner-manual-vi--my2026")
    row = {
        "period_id": "period-1",
        "section": "Ưu đãi",
        "page": 2,
        "valid_from": "2026-10-01",
        "valid_to": "2026-12-19",
        "end_condition": "fixed_date",
        "date_basis": "invoice_date",
        "date_precision": "day",
        "model_keys": ["vf3"],
        "evidence": "Từ ngày 01/10/2026 đến hết ngày 19/12/2026",
        "review_notes": None,
    }
    registry_store.replace_validity(
        doc.doc_id, doc.checksum_sha256, [row, row | {"period_id": "p2"}]
    )
    registry_store.replace_validity(doc.doc_id, doc.checksum_sha256, [row])  # thay, không cộng dồn
    with engine.connect() as conn:
        assert conn.execute(select(validity_periods.c.period_id)).scalars().all() == ["period-1"]
    with pytest.raises(ValueError, match="bytes khác"):
        registry_store.replace_validity(doc.doc_id, "f" * 64, [row])


def test_catalog_comes_from_vehicle_models_and_import_only_fills_an_empty_db(
    postgres_store, tmp_path, capsys
):
    import yaml

    from scripts.registry import import_registry

    _, engine, _ = postgres_store
    registry_store = RegistryStore(make_session_factory(engine))
    assert registry_store.catalog()[0] == []
    vf8 = VehicleModel(model_key="vf8", name="VF 8", group="SUV", aliases=["VF8"])
    new_gen = VehicleModel(
        model_key="vf8-new-gen", name="VF 8 thế hệ mới", group="SUV", aliases=["VF 8 All New"]
    )
    (tmp_path / "registry").mkdir()
    export = Registry(vehicles=[new_gen, vf8]).model_dump(mode="json")
    (tmp_path / "registry" / "registry.yaml").write_text(yaml.safe_dump(export, allow_unicode=True))

    import_registry(registry_store, tmp_path)
    rows, digest = registry_store.catalog()
    assert rows == [
        {"model": "VF 8", "group": "SUV", "aliases": ["VF8"]},
        {"model": "VF 8 thế hệ mới", "group": "SUV", "aliases": ["VF 8 All New"]},
    ]
    assert len(digest) == 64 and registry_store.catalog()[1] == digest
    with pytest.raises(ValueError, match="DB mới"):
        import_registry(registry_store, tmp_path)
