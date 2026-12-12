"""Smoke test Phase 0: ingest → export_snapshot → load_snapshot → load_retrievers(bm25) → search.

Lưới an toàn cho refactor (docs/REFACTOR-ROADMAP.md): chạy `pytest tests -q -m smoke`.
"""

import pytest

from src.core.config import RetrievalConfig, Settings
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.export import export_snapshot
from src.ingestion.pipeline import IngestionPipeline
from src.retrieval.factory import load_retrievers
from src.retrieval.runfile import load_snapshot

pytestmark = [pytest.mark.integration, pytest.mark.smoke]


def test_smoke_ingest_to_bm25_search(postgres_store, tmp_path, markdown_file, make_document):
    store, _, _ = postgres_store
    chunker = FixedSizeChunker()
    result = IngestionPipeline(store, chunker).ingest(markdown_file, make_document(markdown_file))

    documents, chunks = store.read_snapshot(chunk_config_hash=chunker.config_hash())
    exported = export_snapshot(documents, chunks, chunker, tmp_path / "processed")
    snapshot = load_snapshot(tmp_path / "processed")
    assert snapshot.snapshot_id == exported["snapshot_id"]
    assert snapshot.chunks == result.chunks

    retrievers = load_retrievers(
        Settings(_env_file=None), config=RetrievalConfig(), snapshot=snapshot, methods=["bm25"]
    )
    hits = retrievers["bm25"].search("áp suất lốp", top_k=3)
    assert hits and hits[0].chunk.section_path == ["An toàn"], hits
