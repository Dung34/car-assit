import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from alembic import command
from sqlalchemy import insert, inspect, select, text, update
from sqlalchemy.exc import IntegrityError

from scripts.ingest import main
from src.domain.documents import Chunk, DocType
from src.domain.errors import MetadataConflictError
from src.domain.figures import Callout, Figure, FigureDescription, Icon, IconOccurrence
from src.domain.ports import DocumentStore
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.errors import IngestionError
from src.ingestion.export import export_snapshot
from src.ingestion.parsers.markdown import MarkdownParser
from src.ingestion.parsers.pdf import PDFParser
from src.ingestion.pipeline import IngestionPipeline
from src.storage.models import documents, figures, icons
from src.storage.repositories.snapshots import SnapshotStore

pytestmark = pytest.mark.integration


def test_store_roundtrip_duplicate_conflict_and_delete(
    postgres_store, markdown_file, make_document
):
    store, _, _ = postgres_store
    assert isinstance(store, DocumentStore)
    document = make_document(markdown_file)
    pipeline = IngestionPipeline(store, FixedSizeChunker())
    result = pipeline.ingest(markdown_file, document)
    assert result.status == "stored"
    assert store.get_document(document.doc_id) == document
    assert store.get_chunk(result.chunks[0].chunk_id) == result.chunks[0]
    assert store.list_documents() == [document]
    assert store.list_chunks(document.doc_id) == result.chunks
    assert store.list_chunks("missing") == []
    assert store.get_chunk("missing") is None
    assert store.get_document("missing") is None
    assert pipeline.ingest(markdown_file, document).status == "duplicate"
    assert len(store.list_chunks()) == len(result.chunks)
    with pytest.raises(ValueError, match="different content"):
        store.add(document.model_copy(update={"checksum_sha256": "0" * 64}), result.chunks)
    store.delete_doc(document.doc_id)
    assert store.list_documents() == []
    assert store.list_chunks() == []


def test_chunk_insert_failure_rolls_back_document(postgres_store, markdown_file, make_document):
    store, _, _ = postgres_store
    document = make_document(markdown_file)
    from src.ingestion.parsers.markdown import MarkdownParser

    chunks = FixedSizeChunker().chunk(MarkdownParser().parse(markdown_file, document))
    with pytest.raises(IntegrityError):
        store.add(document, [chunks[0], chunks[0]])
    assert store.get_document(document.doc_id) is None
    assert store.list_chunks() == []
    assert store.add(document, chunks)  # The session remains usable after rollback.


def test_concurrent_duplicate_only_inserts_once(postgres_store, markdown_file, make_document):
    store, _, _ = postgres_store
    document = make_document(markdown_file)
    pipeline = IngestionPipeline(store, FixedSizeChunker())
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: pipeline.ingest(markdown_file, document), range(2)))
    assert sorted(r.status for r in results) == ["duplicate", "stored"]
    assert len(store.list_documents()) == 1
    assert len(store.list_chunks()) == len(results[0].chunks)


def test_concurrent_rechunk_creates_each_config_once(postgres_store, markdown_file, make_document):
    store, _, _ = postgres_store
    document = make_document(markdown_file)
    barrier = Barrier(6)
    chunkers = [FixedSizeChunker(), FixedSizeChunker(50, 5)]

    def ingest(index):
        pipeline = IngestionPipeline(store, chunkers[index % 2])
        barrier.wait(timeout=10)
        return pipeline.ingest(markdown_file, document)

    with ThreadPoolExecutor(max_workers=6) as executor:
        results = list(executor.map(ingest, range(6)))
    assert len(store.list_documents()) == 1
    assert sorted(result.status for result in results) == [
        "duplicate",
        "duplicate",
        "duplicate",
        "duplicate",
        "rechunked",
        "stored",
    ]
    for chunker in chunkers:
        expected = chunker.chunk(MarkdownParser().parse(markdown_file, document))
        assert store.list_chunks(chunk_config_hash=chunker.config_hash()) == expected


def test_snapshot_contents_is_repeatable_read(
    postgres_store, publish, markdown_file, make_document
):
    store, engine, _ = postgres_store
    document = make_document(markdown_file)
    result = IngestionPipeline(store, FixedSizeChunker()).ingest(markdown_file, document)
    snapshot_id = publish(FixedSizeChunker().config_hash(), activate=False)
    docs, chunks, _ = SnapshotStore(store.sessions).contents(snapshot_id)
    assert (docs, chunks) == ([document], result.chunks)
    with store.sessions() as session:
        session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        assert session.connection().get_isolation_level() == "REPEATABLE READ"
    with engine.connect() as connection:
        assert connection.get_isolation_level() == "READ COMMITTED"


def test_migration_up_down_up(postgres_store, markdown_file, make_document):
    store, engine, config = postgres_store
    with engine.connect() as connection:
        schema = connection.execute(text("SELECT current_schema()")).scalar_one()
    document = make_document(markdown_file)
    result = IngestionPipeline(store, FixedSizeChunker()).ingest(markdown_file, document)
    assert {"documents", "chunks", "alembic_version"} <= set(
        inspect(engine).get_table_names(schema=schema)
    )
    assert "section_id" in {
        column["name"] for column in inspect(engine).get_columns("chunks", schema=schema)
    }
    command.downgrade(config, "0001")
    assert "section_id" not in {
        column["name"] for column in inspect(engine).get_columns("chunks", schema=schema)
    }
    command.upgrade(config, "head")
    assert store.get_document(document.doc_id) == document
    assert len(store.list_chunks()) == len(result.chunks)
    assert all(c.section_id is None for c in store.list_chunks())
    command.downgrade(config, "base")
    assert "documents" not in inspect(engine).get_table_names(schema=schema)
    command.upgrade(config, "head")
    assert "chunks" in inspect(engine).get_table_names(schema=schema)


def test_pdf_markdown_duplicate_then_cli_export(
    postgres_store, publish, tmp_path, pdf_file, markdown_file, make_document
):
    store, _, _ = postgres_store
    pipeline = IngestionPipeline(store, FixedSizeChunker())
    statuses = [
        pipeline.ingest(path, make_document(path, doc_id=doc_id)).status
        for path, doc_id in (
            (pdf_file, "fx-pdf"),
            (markdown_file, "fx-md"),
            (markdown_file, "fx-md"),
        )
    ]
    assert statuses == ["stored", "stored", "duplicate"]
    config = tmp_path / "config.yaml"
    config.write_text("ingestion: {figures: {enabled: false}}")
    output = tmp_path / "data"
    export = ["--export-only", "--config", str(config), "--data-dir", str(output)]
    assert main(export) == 1  # Chưa có snapshot active
    snapshot_id = publish(FixedSizeChunker().config_hash())
    assert main(export) == 0
    snapshot = json.loads((output / "processed" / "snapshot.json").read_text())
    assert snapshot["snapshot_id"] == snapshot_id
    assert snapshot["num_documents"] == 2
    chunks = [
        Chunk.model_validate_json(line)
        for line in (output / "processed" / "chunks.jsonl").read_text().splitlines()
    ]
    assert any(chunk.page_start == 3 for chunk in chunks)
    assert any(chunk.section_path == ["An toàn"] for chunk in chunks)
    assert snapshot["num_chunks"] == len(chunks)


def test_rechunk_preserves_configs_and_exports_selected_only(
    postgres_store, publish, tmp_path, markdown_file, make_document
):
    store, _, _ = postgres_store
    markdown_file.write_text("# Root\n" + "long text " * 300, encoding="utf-8")
    document = make_document(markdown_file)
    old, new = FixedSizeChunker(800, 100), FixedSizeChunker(500, 100)
    first = IngestionPipeline(store, old).ingest(markdown_file, document)
    second = IngestionPipeline(store, new).ingest(markdown_file, document)
    assert first.status == "stored" and second.status == "rechunked"
    assert len(store.list_documents()) == 1
    assert len(store.list_chunks()) == len(first.chunks) + len(second.chunks)
    assert store.list_chunks(chunk_config_hash=old.config_hash()) == first.chunks
    assert store.list_chunks(chunk_config_hash=new.config_hash()) == second.chunks
    duplicate = IngestionPipeline(store, new).ingest(markdown_file, document)
    assert duplicate.status == "duplicate"
    assert len(store.list_chunks()) == len(first.chunks) + len(second.chunks)
    for chunker, expected in [(old, first.chunks), (new, second.chunks)]:
        snapshot_id = publish(chunker.config_hash(), activate=False)
        docs, chunks, _ = SnapshotStore(store.sessions).contents(snapshot_id)
        result = export_snapshot(snapshot_id, docs, chunks, tmp_path / chunker.config_hash())
        assert result["num_chunks"] == len(expected)
        assert chunks == expected


def test_metadata_conflict_update_all_configs_and_snapshot(
    postgres_store, publish, markdown_file, make_document
):
    store, _, _ = postgres_store
    document = make_document(markdown_file)
    first, second = FixedSizeChunker(), FixedSizeChunker(50, 5)
    for chunker in (first, second):
        IngestionPipeline(store, chunker).ingest(markdown_file, document)
    snapshot_id = publish(first.config_hash())
    corrected = document.model_copy(
        update={
            "model_year": 2025,
            "doc_type": DocType.WARRANTY_POLICY,
        }
    )
    pipeline = IngestionPipeline(store, first)
    with pytest.raises(MetadataConflictError, match="model_year"):
        pipeline.ingest(markdown_file, corrected)
    assert store.get_document(document.doc_id) == document
    result = pipeline.ingest(markdown_file, corrected, update_metadata=True)
    assert result.status == "metadata_updated"
    assert all(
        c.model_year == 2025 and c.doc_type == "warranty_policy" for c in store.list_chunks()
    )
    # Snapshot đã phát hành giữ metadata lúc tạo; snapshot sau mới nhận bản sửa
    snapshots = SnapshotStore(store.sessions)
    assert snapshots.contents(snapshot_id)[0][0].model_year == 2024
    docs, chunks, _ = snapshots.contents(publish(first.config_hash()))
    assert docs[0].model_year == 2025 and all(c.model_year == 2025 for c in chunks)
    renamed = corrected.model_copy(update={"doc_id": "renamed-source"})
    for update_metadata in (False, True):
        with pytest.raises(MetadataConflictError, match="doc_id"):
            pipeline.ingest(markdown_file, renamed, update_metadata=update_metadata)
    assert store.get_document("renamed-source") is None


def test_metadata_update_rolls_back_if_new_chunk_set_fails(
    postgres_store, markdown_file, make_document
):
    store, _, _ = postgres_store
    document = make_document(markdown_file)
    IngestionPipeline(store, FixedSizeChunker()).ingest(markdown_file, document)
    before = store.list_chunks()
    corrected = document.model_copy(update={"model_year": 2025})
    chunks = FixedSizeChunker(50, 5).chunk(MarkdownParser().parse(markdown_file, corrected))
    with pytest.raises(IntegrityError):
        store.write(corrected, [chunks[0], chunks[0]], update_metadata=True)
    assert store.get_document(document.doc_id) == document
    assert store.list_chunks() == before


def test_nul_duplicate_headings_and_nested_paths_reach_postgres(
    postgres_store, markdown_file, make_document
):
    store, _, _ = postgres_store
    markdown_file.write_bytes("intro\n# Pin\n## Sạ\x00c\nNội dung\x00 thử\n# PIN\nKhác".encode())
    document = make_document(markdown_file)
    result = IngestionPipeline(store, FixedSizeChunker()).ingest(markdown_file, document)
    assert result.status == "stored" and any("NUL" in w for w in result.warnings)
    chunks = store.list_chunks(document.doc_id)
    assert {c.section_id for c in chunks} == {"~intro", "pin", "pin~2"}
    assert any(c.section_path == ["Pin", "Sạc"] for c in chunks)
    assert all("\x00" not in c.text for c in chunks)


def test_snapshot_falls_back_to_chunks_of_another_config(
    postgres_store, publish, tmp_path, markdown_file, make_document
):
    """Chưa chạy lại theo config yêu cầu thì ghim bộ đang có; export rỗng bị từ chối."""
    store, _, _ = postgres_store
    document = make_document(markdown_file)
    IngestionPipeline(store, FixedSizeChunker()).ingest(markdown_file, document)
    with pytest.raises(IngestionError, match="không có tài liệu"):
        export_snapshot("tool-snap-x", [], [], tmp_path)
    assert not (tmp_path / "snapshot.json").exists()
    snapshot_id = publish(FixedSizeChunker(50, 5).config_hash(), activate=False)
    docs, chunks, _ = SnapshotStore(store.sessions).contents(snapshot_id)
    assert [d.doc_id for d in docs] == [document.doc_id] and chunks
    assert {c.chunk_config_hash for c in chunks} == {FixedSizeChunker().config_hash()}


def test_export_skips_tool_only_fee_regulation(
    postgres_store, publish, tmp_path, markdown_file, make_document
):
    store, _, _ = postgres_store
    document = make_document(markdown_file)
    IngestionPipeline(store, FixedSizeChunker()).ingest(markdown_file, document)
    fee = make_document(
        markdown_file,
        doc_id="vn-fixture-fee",
        doc_type=DocType.FEE_REGULATION,
        model=None,
        source_uri="https://example.gov.vn/fee.pdf",
        checksum_sha256="b" * 64,
    )
    # Tool-only source: a documents row without chunks, as register_tool_source stores it
    with store.sessions.begin() as session:
        session.execute(insert(documents).values(**fee.model_dump()))
    snapshot_id = publish(FixedSizeChunker().config_hash(), activate=False)
    docs, chunks, versions = SnapshotStore(store.sessions).contents(snapshot_id)
    assert [d.doc_id for d in docs] == [document.doc_id]
    exported = export_snapshot(snapshot_id, docs, chunks, tmp_path, versions=versions)
    assert exported["num_documents"] == 1


def test_figures_round_trip_and_keep_reviewed_status(postgres_store, pdf_file, make_document):
    store, _, config = postgres_store
    command.upgrade(config, "0004")
    document = make_document(pdf_file)
    chunk = FixedSizeChunker().chunk(PDFParser().parse(pdf_file, document))
    description = FigureDescription(description_vi="Mô tả")
    figure = Figure(
        figure_id=f"{document.doc_id}#fig-001-01",
        doc_id=document.doc_id,
        pdf_page=1,
        bbox=[1.0, 2.0, 3.0, 4.0],
        image_path="figures/x.png",
        image_sha256="a" * 64,
        callouts=[Callout(label="A", text="Đèn")],
        description=description,
        vlm_model="fake/vlm",
        prompt_version="figure.v1",
    )
    store.write(document, chunk, figures=[figure])
    assert store.list_figures([document.doc_id]) == [figure]

    with store.sessions.begin() as session:
        session.execute(update(figures).values(status="approved"))
    store.write(document, chunk, figures=[figure.model_copy(update={"pdf_page": 2})])
    with store.sessions() as session:
        row = session.execute(select(figures.c.pdf_page, figures.c.status)).one()
    assert tuple(row) == (2, "approved")

    icon = Icon(
        icon_id=f"{document.doc_id}#icon-abcd",
        doc_id=document.doc_id,
        phash="abcd",
        image_path="figures/i.png",
        name_vi="Đèn",
        description_vi="Mô tả nguồn",
        occurrences=[IconOccurrence(pdf_page=1, bbox=[1.0, 2.0, 3.0, 4.0], name_vi="Đèn")],
    )
    store.write(document, chunk, icons=[icon])
    store.write(document, chunk, icons=[icon])
    with store.sessions() as session:
        assert session.execute(select(icons.c.name_vi)).scalars().all() == ["Đèn"]

    store.delete_doc(document.doc_id)
    assert store.list_figures([document.doc_id]) == []
    with store.sessions() as session:
        assert session.execute(select(icons.c.icon_id)).first() is None
