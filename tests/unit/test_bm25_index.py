from pathlib import Path

from src.domain.documents import Chunk
from src.domain.ports import Indexer
from src.retrieval.bm25 import BM25Index

FIXTURE = Path(__file__).parents[1] / "fixtures" / "retrieval" / "chunks.jsonl"
WARRANTY_BATTERY = "fx-vf6-warranty-vi#a1b2c3d4#00001"


def _load_chunks() -> list[Chunk]:
    with FIXTURE.open(encoding="utf-8") as f:
        return [Chunk.model_validate_json(line) for line in f if line.strip()]


def _top(index: BM25Index, query: str) -> str:
    scored = index.get_scores(query)
    return min(scored, key=lambda x: (-x[1], x[0].chunk_id))[0].chunk_id


def test_implements_indexer_protocol():
    assert isinstance(BM25Index(), Indexer)


def test_empty_index_returns_no_scores():
    index = BM25Index()
    assert len(index) == 0
    assert index.get_scores("pin cao áp") == []


def test_rebuild_and_top_hit():
    chunks = _load_chunks()
    index = BM25Index()
    index.rebuild(chunks)
    assert len(index) == len(chunks)
    assert _top(index, "Pin cao áp được bảo hành bao lâu?") == WARRANTY_BATTERY


def test_scores_follow_chunk_id_order():
    index = BM25Index()
    index.rebuild(reversed(_load_chunks()))
    ids = [c.chunk_id for c, _ in index.get_scores("lốp")]
    assert ids == sorted(ids)


def test_rebuild_replaces_previous_corpus():
    chunks = _load_chunks()
    index = BM25Index()
    index.rebuild(chunks)
    index.rebuild([c for c in chunks if c.doc_id == "fx-vf6-2025-manual-en"])
    assert {c.doc_id for c in index.chunks} == {"fx-vf6-2025-manual-en"}


def test_index_upserts_by_chunk_id():
    chunks = _load_chunks()
    index = BM25Index()
    index.index(chunks[:5])
    index.index(chunks[3:])
    assert len(index) == len(chunks)


def test_delete_doc():
    chunks = _load_chunks()
    index = BM25Index()
    index.rebuild(chunks)
    index.delete_doc("fx-vf6-warranty-vi")
    assert all(c.doc_id != "fx-vf6-warranty-vi" for c in index.chunks)
    assert len(index) == sum(c.doc_id != "fx-vf6-warranty-vi" for c in chunks)


def test_query_without_tokens_scores_zero():
    index = BM25Index()
    index.rebuild(_load_chunks())
    assert all(s == 0.0 for _, s in index.get_scores("?!..."))


def test_idf_rare_token_higher_than_common():
    index = BM25Index()
    index.rebuild(_load_chunks())
    assert index.idf("auto") > index.idf("lốp")
    assert index.idf("khôngcótrongcorpus") == 0.0


def _chunk(chunk_id: str, text: str) -> Chunk:
    base = _load_chunks()[0]
    return base.model_copy(update={"chunk_id": f"{base.doc_id}#a1b2c3d4#{chunk_id}", "text": text})


def test_unaccented_query_matches_accented_chunk():
    index = BM25Index()
    index.rebuild([_chunk("00001", "áp suất lốp trước"), _chunk("00002", "đèn báo rẽ")])
    assert _top(index, "ap suat lop").endswith("00001")


def test_accented_query_prefers_exact_word_over_unaccented_collision():
    index = BM25Index()
    index.rebuild(
        [
            _chunk("00001", "đầu sạc cắm vào xe"),
            _chunk("00002", "dầu phanh loại tốt"),
            _chunk("00003", "x"),
        ]
    )
    assert _top(index, "dầu").endswith("00002")
    assert _top(index, "đầu").endswith("00001")
