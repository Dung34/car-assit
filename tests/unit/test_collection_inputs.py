"""Exercise the collection-to-ingestion handoff without live HTTP or PostgreSQL."""

import ast
import socket
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from scripts import ingest
from scripts.scape.common.paths import source_path
from scripts.scape.inputs import load_local_inputs, load_manifest
from src.domain.documents import DocumentWriteResult


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Local ingestion must not open a network connection")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr("scripts.scape.common.http.urlopen", forbidden)


@pytest.mark.parametrize(
    "kind,file_format,relative_path",
    [
        ("spec_sheet", "pdf", "raw/brochures/local-document.pdf"),
        ("manual", "pdf", "raw/manuals/pdf/local-document.pdf"),
        ("manual", "markdown", "raw/manuals/html/local-document.md"),
        ("warranty_policy", "pdf", "raw/warranty/local-document.pdf"),
        ("sales_policy", "pdf", "raw/sale-policies/local-document.pdf"),
    ],
)
def test_four_groups_ingest_existing_files_without_collection_side_effects(
    kind,
    file_format,
    relative_path,
    tmp_path,
    pdf_file,
    markdown_file,
    make_document,
    monkeypatch,
):
    source = pdf_file if file_format == "pdf" else markdown_file
    document = make_document(source, doc_id="local-document", doc_type=kind)
    target = tmp_path / relative_path
    assert source_path(tmp_path / "raw", document) == target
    target.parent.mkdir(parents=True)
    target.write_bytes(source.read_bytes())
    catalog = tmp_path / "sources.yaml"
    catalog.write_text(yaml.safe_dump({"sources": [document.model_dump(mode="json")]}))
    before = catalog.read_bytes()
    assert load_local_inputs(catalog, tmp_path) == [(target, document)]

    engine = Mock()
    store = Mock(spec=ingest.PostgresDocumentStore)
    written = {}

    def write(document, chunks, **kwargs):
        written.update(document=document, chunks=chunks)
        return DocumentWriteResult(document=document, chunks=chunks, status="stored")

    store.write.side_effect = write
    store.read_snapshot.side_effect = lambda **kwargs: ([written["document"]], written["chunks"])
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    monkeypatch.setattr(ingest, "make_engine", lambda uri: engine)
    monkeypatch.setattr(ingest, "make_session_factory", lambda engine: object())
    monkeypatch.setattr(ingest, "PostgresDocumentStore", lambda factory: store)
    assert ingest.main(["--manifest", str(catalog), "--data-dir", str(tmp_path)]) == 0
    assert written["document"] == document
    assert written["chunks"]
    assert (tmp_path / "processed/chunks.jsonl").is_file()
    assert catalog.read_bytes() == before
    assert target.read_bytes() == source.read_bytes()
    engine.dispose.assert_called_once()


def test_missing_local_file_fails_before_database_or_download(
    tmp_path,
    markdown_file,
    make_document,
    monkeypatch,
    capsys,
):
    document = make_document(markdown_file)
    catalog = tmp_path / "sources.yaml"
    catalog.write_text(yaml.safe_dump({"sources": [document.model_dump(mode="json")]}))
    original = catalog.read_bytes()
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused")
    monkeypatch.setattr(ingest, "make_engine", lambda uri: pytest.fail("No DB for missing input"))
    assert ingest.main(["--manifest", str(catalog), "--data-dir", str(tmp_path)]) == 1
    assert "run the collector before ingestion" in capsys.readouterr().err
    assert catalog.read_bytes() == original
    assert not (tmp_path / "raw").exists()


def test_pending_source_is_reported_and_does_not_hide_invalid_entries(
    tmp_path,
    markdown_file,
    make_document,
    caplog,
):
    ready = make_document(markdown_file).model_dump(mode="json")
    pending = ready | {"doc_id": "pending-source", "checksum_sha256": None, "retrieved_at": None}
    catalog = tmp_path / "sources.yaml"
    catalog.write_text(yaml.safe_dump({"sources": [ready, pending]}))
    assert [doc.doc_id for doc in load_manifest(catalog)] == [ready["doc_id"]]
    assert "pending-source" in caplog.text
    pending["unexpected"] = True
    catalog.write_text(yaml.safe_dump({"sources": [ready, pending]}))
    with pytest.raises(ValueError):
        load_manifest(catalog)


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", " "),
        ("source_uri", ""),
        ("model", "bad\x00model"),
        ("retrieved_at", "2026-11-07T00:00:00"),
        ("checksum_sha256", "bad"),
    ],
)
def test_pending_metadata_is_validated_before_filtering(
    field,
    value,
    tmp_path,
    markdown_file,
    make_document,
):
    pending = make_document(markdown_file).model_dump(mode="json")
    pending.update(checksum_sha256=None, retrieved_at=None)
    pending[field] = value
    catalog = tmp_path / "sources.yaml"
    catalog.write_text(yaml.safe_dump({"sources": [pending]}))
    with pytest.raises(ValueError):
        load_manifest(catalog)


def test_ingest_rejects_fetch_option():
    with pytest.raises(SystemExit) as result:
        ingest.build_parser().parse_args(["--manifest", "sources.yaml", "--fetch"])
    assert result.value.code == 2


def test_core_ingestion_has_no_collector_or_network_imports():
    root = Path(__file__).resolve().parents[2] / "src/ingestion"
    forbidden = ("scripts", "urllib", "requests", "httpx", "playwright")
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
            elif isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            else:
                continue
            assert not any(
                module == prefix or module.startswith(prefix + ".")
                for module in modules
                for prefix in forbidden
            ), f"{path}: ingestion depends on a collector or network client"
