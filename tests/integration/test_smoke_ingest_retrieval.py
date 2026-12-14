"""Smoke test: ingest → phát hành snapshot → export → load_retrievers(bm25) → search.

Lưới an toàn khi sửa luồng chính: chạy `pytest tests -q -m smoke`.
"""

import pytest
from alembic import command

from src.core.config import RetrievalConfig, Settings
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.export import export_snapshot
from src.ingestion.pipeline import IngestionPipeline
from src.retrieval.factory import load_retrievers
from src.retrieval.runfile import load_snapshot
from src.storage.repositories.snapshots import SnapshotStore

pytestmark = [pytest.mark.integration, pytest.mark.smoke]


def test_smoke_ingest_to_bm25_search(
    postgres_store, publish, tmp_path, markdown_file, make_document
):
    store, _, config = postgres_store
    command.upgrade(config, "head")  # Model `documents` cần mọi cột tới migration mới nhất
    chunker = FixedSizeChunker()
    result = IngestionPipeline(store, chunker).ingest(markdown_file, make_document(markdown_file))

    snapshot_id = publish(chunker.config_hash())
    documents, chunks, versions = SnapshotStore(store.sessions).contents(snapshot_id)
    exported = export_snapshot(
        snapshot_id, documents, chunks, tmp_path / "processed", versions=versions
    )
    snapshot = load_snapshot(tmp_path / "processed")
    assert snapshot.snapshot_id == exported["snapshot_id"]
    assert snapshot.chunks == result.chunks

    retrievers = load_retrievers(
        Settings(_env_file=None), config=RetrievalConfig(), snapshot=snapshot, methods=["bm25"]
    )
    hits = retrievers["bm25"].search("áp suất lốp", top_k=3)
    assert hits and hits[0].chunk.section_path == ["An toàn"], hits
