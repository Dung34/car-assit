import hashlib
import json
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
import yaml

from scripts.ingest import main
from scripts.scape.inputs import load_manifest
from src.domain.documents import Chunk, DocumentWriteResult
from src.domain.ports import DocumentStore
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.errors import IngestionError
from src.ingestion.export import export_snapshot
from src.ingestion.pipeline import IngestionPipeline
from src.ingestion.source_paths import source_path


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
    store.write.assert_called_once_with(
        document, result.chunks, figures=[], icons=[], update_metadata=False
    )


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


def test_export_roundtrip(tmp_path, markdown_file, make_document):
    document = make_document(markdown_file)
    result = IngestionPipeline(successful_store(), FixedSizeChunker()).ingest(
        markdown_file, document
    )
    output = tmp_path / "processed"
    exported = export_snapshot(
        "tool-snap-x", [document], list(reversed(result.chunks)), output,
        created_at=datetime(2027, 1, 1, tzinfo=UTC),
    )  # fmt: skip
    assert exported["snapshot_id"] == "tool-snap-x"
    payload = (output / "chunks.jsonl").read_bytes()
    assert hashlib.sha256(payload).hexdigest() == exported["chunks_sha256"]
    loaded = [Chunk.model_validate_json(line) for line in payload.splitlines()]
    assert loaded == result.chunks
    assert json.loads((output / "snapshot.json").read_text())["num_chunks"] == len(loaded)
    with pytest.raises(IngestionError, match="không có tài liệu"):
        export_snapshot("tool-snap-y", [], [], output)
    assert (output / "chunks.jsonl").read_bytes() == payload


def test_export_rejects_missing_sources(tmp_path, markdown_file, make_document):
    document = make_document(markdown_file)
    result = IngestionPipeline(successful_store(), FixedSizeChunker()).ingest(
        markdown_file, document
    )
    another = document.model_copy(update={"doc_id": "missing-source"})
    with pytest.raises(IngestionError, match="missing-source"):
        export_snapshot("tool-snap-x", [document, another], result.chunks, tmp_path)
    assert not (tmp_path / "snapshot.json").exists()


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
    assert store.write.call_args.kwargs == {"figures": [], "icons": [], "update_metadata": True}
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


def test_cli_missing_database_and_bad_options(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main(["--export-only", "--env-file", str(tmp_path / "absent.env")]) == 1
    assert "DATABASE_URL" in capsys.readouterr().err
