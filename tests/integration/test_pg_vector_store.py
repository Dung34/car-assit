"""PgVectorStore, build_index và run_retrieval (dense) trên Postgres thật.

Cần TEST_DATABASE_URL trỏ tới Postgres local (docker compose up -d), KHÔNG dùng Supabase pooler:
pooler bỏ qua search_path nên test chạy vào schema public.
"""

import hashlib
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path

import numpy as np
import pytest
from alembic import command

from scripts.ask import main as ask_main
from scripts.build_index import main as build_index_main
from scripts.run_retrieval import main as run_retrieval_main
from src.core.config import get_settings
from src.core.errors import RetrievalError
from src.domain.documents import Document
from src.domain.evaluation import RunRecord
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.export import export_snapshot
from src.ingestion.pipeline import IngestionPipeline
from src.retrieval.dense import DenseRetriever
from src.retrieval.indexer import VectorIndexer
from src.storage.models import EMBEDDING_DIM
from src.storage.repositories.snapshots import SnapshotStore
from src.storage.vector_store import PgVectorStore
from tests.unit.fakes import FakeEmbedder, FakeVectorStore, load_chunks

pytestmark = pytest.mark.integration

APP = Path(__file__).parents[2]
CONTRACT = APP / "tests" / "fixtures" / "contract"
MODEL = "fake/model"


@pytest.fixture
def pg(postgres_store):
    """Schema tạm đã migrate tới head, kèm 28 chunk fixture (6 doc) trong bảng chunks."""
    store, _, config = postgres_store
    command.upgrade(config, "head")
    chunks = load_chunks()
    for doc_id, group in groupby(chunks, key=lambda c: c.doc_id):
        group = list(group)
        first = group[0]
        document = Document.model_validate(
            {
                "doc_id": doc_id,
                "title": doc_id,
                "source_uri": f"upload://{doc_id}",
                "format": "pdf" if first.page_start is not None else "markdown",
                "doc_type": first.doc_type,
                "model": first.model,
                "model_year": first.model_year,
                "language": first.language,
                "checksum_sha256": hashlib.sha256(doc_id.encode()).hexdigest(),
                "retrieved_at": datetime(2026, 11, 2, tzinfo=UTC),
            }
        )
        store.write(document, group)
    return store, chunks


@pytest.fixture
def fresh_settings():
    # get_settings() cache theo process: xóa để đọc DATABASE_URL của schema tạm, và xóa lại
    # sau test để test khác không dùng URL của schema đã bị drop
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _store(doc_store, chunks) -> PgVectorStore:
    return PgVectorStore(doc_store.sessions)


def _axis(i: int, scale: float = 1.0) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[i] = scale
    return v


def test_add_upsert_and_model_isolation(pg):
    doc_store, chunks = pg
    store = _store(doc_store, chunks)
    store.add(MODEL, [(c, _axis(i, i + 1)) for i, c in enumerate(chunks[:4])])
    assert store.existing_ids(MODEL) == {c.chunk_id for c in chunks[:4]}
    assert store.existing_ids("other/model") == set()
    assert store.get_chunks(MODEL) == {c.chunk_id: c for c in chunks[:4]}

    store.add(MODEL, [(chunks[0], _axis(3))])
    hits = store.search(MODEL, _axis(3), top_k=2)
    assert {c.chunk_id for c, _ in hits} == {chunks[0].chunk_id, chunks[3].chunk_id}
    assert [s for _, s in hits] == pytest.approx([1.0, 1.0])
    assert store.search("other/model", _axis(0), top_k=5) == []


def test_search_matches_reference_cosine(pg):
    doc_store, chunks = pg
    rng = np.random.default_rng(0)
    vectors = rng.normal(size=(len(chunks), EMBEDDING_DIM)).tolist()
    items = list(zip(chunks, vectors, strict=True))
    pg_store, memory = _store(doc_store, chunks), FakeVectorStore()
    pg_store.add(MODEL, items)
    memory.add(MODEL, items)
    only = {chunks[0].doc_id, chunks[-1].doc_id}
    for query in rng.normal(size=(3, EMBEDDING_DIM)).tolist():
        for doc_ids in (None, only):
            got = pg_store.search(MODEL, query, top_k=7, doc_ids=doc_ids)
            want = memory.search(MODEL, query, top_k=7, doc_ids=doc_ids)
            assert [c for c, _ in got] == [c for c, _ in want]
            # Vector lưu halfvec (16 bit): điểm lệch cỡ 1e-5, thứ hạng giữ nguyên (dòng trên)
            assert [s for _, s in got] == pytest.approx([s for _, s in want], abs=1e-4)
    assert pg_store.search(MODEL, vectors[0], top_k=0) == []
    assert pg_store.search(MODEL, vectors[0], top_k=5, doc_ids=set()) == []


def test_ties_broken_by_chunk_id(pg):
    doc_store, chunks = pg
    store = _store(doc_store, chunks)
    store.add(MODEL, [(c, _axis(0)) for c in chunks[:5]])
    ids = [c.chunk_id for c, _ in store.search(MODEL, _axis(0), top_k=5)]
    assert ids == sorted(ids)


def test_snapshot_scope(pg, publish):
    doc_store, chunks = pg
    _store(doc_store, chunks).add(MODEL, [(c, _axis(0)) for c in chunks[:3]])
    other = PgVectorStore(doc_store.sessions, snapshot_id="tool-snap-missing")
    assert other.existing_ids(MODEL) == set()
    assert other.search(MODEL, _axis(0), top_k=5) == []
    pinned = PgVectorStore(
        doc_store.sessions, snapshot_id=publish(chunks[0].chunk_config_hash, activate=False)
    )
    assert pinned.existing_ids(MODEL) == {c.chunk_id for c in chunks[:3]}


def test_delete_doc(pg):
    doc_store, chunks = pg
    store = _store(doc_store, chunks)
    first, last = chunks[0], chunks[-1]  # Hai doc khác nhau
    store.add(MODEL, [(c, _axis(i)) for i, c in enumerate([first, last])])

    store.delete_doc(first.doc_id)
    assert store.existing_ids(MODEL) == {last.chunk_id}
    # Xóa document ở phía Ingestion → vector xóa theo (ON DELETE CASCADE)
    doc_store.delete_doc(last.doc_id)
    assert store.existing_ids(MODEL) == set()


def test_add_rejects_wrong_dim_and_unknown_chunk(pg):
    doc_store, chunks = pg
    store = _store(doc_store, chunks)
    with pytest.raises(RetrievalError, match="chiều"):
        store.add(MODEL, [(chunks[0], [1.0, 0.0])])
    ghost = chunks[0].model_copy(update={"chunk_id": "fx-ghost#a1b2c3d4#00000"})
    with pytest.raises(RetrievalError, match="ingest"):
        store.add(MODEL, [(ghost, _axis(0))])
    assert store.existing_ids(MODEL) == set()


def test_indexer_skips_embedded_chunks_and_dense_search(pg):
    doc_store, chunks = pg
    embedder = FakeEmbedder(dim=EMBEDDING_DIM)
    store = _store(doc_store, chunks)
    VectorIndexer(embedder, store).index(chunks)
    VectorIndexer(embedder, store).index(chunks)
    assert len(embedder.calls) == 1 and len(embedder.calls[0]) == len(chunks)

    results = DenseRetriever(embedder, store).search(chunks[4].text, top_k=3)
    assert results[0].chunk.chunk_id == chunks[4].chunk_id
    assert [r.rank for r in results] == [1, 2, 3]


def _ingest(store, path, document):
    return IngestionPipeline(store, FixedSizeChunker()).ingest(path, document)


def test_build_index_then_run_retrieval_pg(
    postgres_store,
    publish,
    markdown_file,
    make_document,
    tmp_path,
    monkeypatch,
    fresh_settings,
    capsys,
):
    doc_store, _, config = postgres_store
    command.upgrade(config, "head")
    embedder = FakeEmbedder(dim=EMBEDDING_DIM, model_name=get_settings().embedding_model)
    monkeypatch.setattr("scripts.build_index.make_embedder", lambda settings: embedder)
    monkeypatch.setattr("src.retrieval.factory.make_embedder", lambda settings: embedder)
    chunker = FixedSizeChunker()
    processed = tmp_path / "processed"

    def export() -> str:
        snapshot_id = publish(chunker.config_hash(), activate=False)
        docs, chunks, _ = SnapshotStore(doc_store.sessions).contents(snapshot_id)
        return export_snapshot(snapshot_id, docs, chunks, processed)["snapshot_id"]

    assert build_index_main(["--snapshot-dir", str(processed)]) == 1  # Chưa ingest / export
    assert "chạy scripts.ingest trước" in capsys.readouterr().err

    document = make_document(markdown_file)
    chunks = _ingest(doc_store, markdown_file, document).chunks
    snapshot_id = export()
    args = [
        "--snapshot-dir", str(processed),
        "--questions", str(CONTRACT / "eval_questions.jsonl"),
        "--methods", "dense", "hybrid_rrf",
        "--out-dir", str(tmp_path / "runs"),
    ]  # fmt: skip
    # load_retrievers chỉ đọc: chưa build_index thì báo lỗi, không tự embed
    assert run_retrieval_main(args) == 1
    assert "chạy scripts.build_index" in capsys.readouterr().err
    assert embedder.calls == []

    assert build_index_main(["--snapshot-dir", str(processed)]) == 0
    assert f"{snapshot_id}: {len(chunks)}/{len(chunks)} chunk có vector" in capsys.readouterr().out
    assert build_index_main(["--snapshot-dir", str(processed)]) == 0
    assert len(embedder.calls) == 1  # Lần hai không embed lại

    assert run_retrieval_main(args) == 0
    capsys.readouterr()
    assert ask_main([chunks[0].text[:80], "--snapshot-dir", str(processed)]) == 0
    out = capsys.readouterr().out
    assert f"{snapshot_id} · hybrid_rrf" in out and chunks[0].doc_id in out
    # Load hai lần chỉ embed câu hỏi, không embed chunk
    assert all(len(call) == 1 for call in embedder.calls[1:])
    for method in ("dense", "hybrid_rrf"):
        (path,) = (tmp_path / "runs").glob(f"{snapshot_id}__{method}__*.jsonl")
        records = [RunRecord.model_validate_json(x) for x in path.read_text().splitlines()]
        assert records and all(r.hits for r in records)
        assert {h.chunk_id for r in records for h in r.hits} <= {c.chunk_id for c in chunks}

    # Snapshot mới có thêm doc: thiếu vector tới khi build_index; snapshot cũ vẫn chạy được
    old = tmp_path / "old"
    processed.rename(old)
    other = tmp_path / "other.md"
    other.write_text("# Sạc pin\nSạc nhanh DC tối đa 150 kW.\n", encoding="utf-8")
    _ingest(doc_store, other, make_document(other, doc_id="fx-other-vi"))
    export()
    assert run_retrieval_main(args) == 1
    assert "chạy scripts.build_index" in capsys.readouterr().err
    assert build_index_main(["--snapshot-dir", str(processed)]) == 0
    assert run_retrieval_main(args) == 0
    assert run_retrieval_main([*args[:1], str(old), *args[2:]]) == 0
