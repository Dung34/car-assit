import hashlib
import json
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
import yaml

from scripts.ingest import _upload_document, main
from scripts.scape.common.paths import source_path
from scripts.scape.inputs import load_manifest
from src.domain.documents import Chunk, DocumentWriteResult
from src.domain.ports import DocumentStore
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.errors import IngestionError
from src.ingestion.export import export_snapshot
from src.ingestion.pipeline import IngestionPipeline


def successful_store():
    store = Mock(spec=DocumentStore)
    store.write.side_effect = lambda document, chunks, **kwargs: DocumentWriteResult(
        document=document, chunks=chunks, status="stored"
    )
    return store


def test_pipeline_commits_chunks_before_return(markdown_file, make_document):
    store = successful_store()
    document = make_document(markdown_file)
    result = IngestionPipeline(store, FixedSizeChunker()).ingest(markdown_file, document)
    assert result.status == "stored"
    assert result.num_pages == 3
    assert result.chunks
    store.write.assert_called_once_with(document, result.chunks, update_metadata=False)


def test_duplicate_returns_original_document_and_chunks(markdown_file, make_document):
    store = Mock(spec=DocumentStore)
    original = make_document(markdown_file)
    chunker = FixedSizeChunker()
    first_store = successful_store()
    original_chunks = IngestionPipeline(first_store, chunker).ingest(markdown_file, original).chunks
    store.write.return_value = DocumentWriteResult(
        document=original, chunks=original_chunks, status="duplicate"
    )
    result = IngestionPipeline(store, chunker).ingest(markdown_file, original)
    assert result.document == original
    assert result.chunks == original_chunks
    assert result.status == "duplicate"
    store.list_documents.assert_not_called()


def test_invalid_input_never_calls_store(markdown_file, make_document):
    store = Mock(spec=DocumentStore)
    document = make_document(markdown_file, checksum_sha256="0" * 64)
    with pytest.raises(IngestionError, match="Checksum"):
        IngestionPipeline(store, FixedSizeChunker()).ingest(markdown_file, document)
    store.write.assert_not_called()


def test_export_roundtrip_and_stable_snapshot(tmp_path, markdown_file, make_document):
    store = successful_store()
    document = make_document(markdown_file)
    chunker = FixedSizeChunker()
    result = IngestionPipeline(store, chunker).ingest(markdown_file, document)
    output = tmp_path / "processed"
    first = export_snapshot([document], result.chunks, chunker, output)
    second = export_snapshot(
        [document],
        list(reversed(result.chunks)),
        chunker,
        output,
        created_at=datetime(2027, 1, 1, tzinfo=UTC),
    )
    assert first["snapshot_id"] == second["snapshot_id"]
    assert second["snapshot_id"].startswith("snap-20261102-")
    payload = (output / "chunks.jsonl").read_bytes()
    assert hashlib.sha256(payload).hexdigest() == second["chunks_sha256"]
    loaded = [Chunk.model_validate_json(line) for line in payload.splitlines()]
    assert loaded == result.chunks
    assert json.loads((output / "snapshot.json").read_text())["num_chunks"] == len(loaded)
    with pytest.raises(IngestionError, match="Missing chunk config"):
        export_snapshot([document], [], FixedSizeChunker(500, 50), output)
    assert (output / "chunks.jsonl").read_bytes() == payload


def test_export_rejects_mixed_config_and_missing_sources(tmp_path, markdown_file, make_document):
    document = make_document(markdown_file)
    old_chunker, new_chunker = FixedSizeChunker(), FixedSizeChunker(50, 5)
    old = IngestionPipeline(successful_store(), old_chunker).ingest(markdown_file, document)
    new = IngestionPipeline(successful_store(), new_chunker).ingest(markdown_file, document)
    with pytest.raises(IngestionError, match="must all use chunk config"):
        export_snapshot([document], old.chunks + new.chunks, new_chunker, tmp_path)
    assert not (tmp_path / "snapshot.json").exists()
    another = document.model_copy(update={"doc_id": "missing-source"})
    with pytest.raises(IngestionError, match="missing-source"):
        export_snapshot([document, another], new.chunks, new_chunker, tmp_path)


def test_metadata_changes_snapshot_identity(tmp_path, markdown_file, make_document):
    document = make_document(markdown_file)
    chunker = FixedSizeChunker()
    result = IngestionPipeline(successful_store(), chunker).ingest(markdown_file, document)
    before = export_snapshot([document], result.chunks, chunker, tmp_path)
    changed = document.model_copy(update={"title": "Corrected title"})
    after = export_snapshot([changed], result.chunks, chunker, tmp_path)
    assert before["snapshot_id"] != after["snapshot_id"]


def test_pipeline_metadata_update_and_rechunk_status(markdown_file, make_document):
    document = make_document(markdown_file)
    chunker = FixedSizeChunker()
    initial = IngestionPipeline(successful_store(), chunker).ingest(markdown_file, document)
    store = Mock(spec=DocumentStore)
    store.write.return_value = DocumentWriteResult(
        document=document,
        chunks=initial.chunks,
        status="metadata_updated",
        metadata_updated=True,
    )
    result = IngestionPipeline(store, chunker).ingest(markdown_file, document, update_metadata=True)
    assert result.status == "metadata_updated" and result.metadata_updated
    assert store.write.call_args.kwargs == {"update_metadata": True}
    store.write.return_value = store.write.return_value.model_copy(
        update={"status": "rechunked", "metadata_updated": False}
    )
    assert IngestionPipeline(store, chunker).ingest(markdown_file, document).status == "rechunked"


def test_manifest_schema_and_duplicate_detection(tmp_path, markdown_file, make_document):
    path = tmp_path / "sources.yaml"
    document = make_document(markdown_file)
    data = document.model_dump(mode="json")
    path.write_text(yaml.safe_dump({"sources": [data]}), encoding="utf-8")
    assert load_manifest(path) == [document]
    assert source_path(tmp_path / "raw", document).name == f"{document.doc_id}.md"
    path.write_text(yaml.safe_dump({"sources": [data, data]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        load_manifest(path)
    path.write_text("sources: {}", encoding="utf-8")
    with pytest.raises(ValueError, match="list"):
        load_manifest(path)


def test_upload_defaults_and_missing_metadata(tmp_path, markdown_file):
    metadata = tmp_path / "metadata.yaml"
    metadata.write_text("doc_type: manual\nmodel: VF 8\n", encoding="utf-8")
    document = _upload_document(markdown_file, metadata)
    assert document.doc_id == f"upload-{document.checksum_sha256[:12]}"
    assert document.effective_date is None
    assert document.format == "markdown"
    metadata.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="doc_type"):
        _upload_document(markdown_file, metadata)


def test_cli_missing_database_and_bad_options(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["--export-only", "--env-file", str(tmp_path / "absent.env")]) == 1
    assert "DATABASE_URL" in capsys.readouterr().err
    assert main(["--file", "missing.md"]) == 1
    assert "must be supplied together" in capsys.readouterr().err
