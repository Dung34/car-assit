import unicodedata
from pathlib import Path

import pytest

from src.core.errors import RetrievalError
from src.domain.documents import Chunk, SearchFilter
from src.domain.ports import Retriever
from src.retrieval.bm25 import BM25Index, BM25Retriever

FIXTURE = Path(__file__).parents[1] / "fixtures" / "retrieval" / "chunks.jsonl"
WARRANTY_DOC = "fx-vf6-warranty-vi"
MANUAL_HV_WARNING = "fx-vf6-2025-manual-vi#a1b2c3d4#00000"
MANUAL_AUTO_HOLD = "fx-vf6-2025-manual-vi#a1b2c3d4#00004"
MANUAL_AUTO_HOLD_EN = "fx-vf6-2025-manual-en#a1b2c3d4#00004"
MANUAL_TIRE_PRESSURE_EN = "fx-vf6-2025-manual-en#a1b2c3d4#00005"


def _load_chunks() -> list[Chunk]:
    with FIXTURE.open(encoding="utf-8") as f:
        return [Chunk.model_validate_json(line) for line in f if line.strip()]


@pytest.fixture
def retriever() -> BM25Retriever:
    index = BM25Index()
    index.rebuild(_load_chunks())
    return BM25Retriever(index)


def _ids(results) -> list[str]:
    return [r.chunk.chunk_id for r in results]


def test_implements_retriever_protocol(retriever):
    assert isinstance(retriever, Retriever)


def test_results_follow_contract(retriever):
    results = retriever.search("áp suất lốp", top_k=10)
    assert results
    assert [r.rank for r in results] == list(range(1, len(results) + 1))
    assert len(set(_ids(results))) == len(results)
    assert all(r.method == "bm25" for r in results)
    assert all(r.score > 0 for r in results)
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True)


def test_deterministic(retriever):
    query = "Pin cao áp được bảo hành bao lâu?"
    assert retriever.search(query, top_k=10) == retriever.search(query, top_k=10)


def test_tie_broken_by_chunk_id():
    base = _load_chunks()[0]
    twins = [
        base.model_copy(update={"doc_id": d, "chunk_id": f"{d}#a1b2c3d4#00000"})
        for d in ("fx-b-doc", "fx-a-doc")
    ]
    # Thêm chunk không liên quan để từ của twins xuất hiện dưới một nửa corpus (IDF dương)
    others = [
        base.model_copy(
            update={"doc_id": f"fx-o{i}-doc", "chunk_id": f"fx-o{i}-doc#a1b2c3d4#00000", "text": t}
        )
        for i, t in enumerate(["Gạt mưa", "Cửa sổ trời", "Ghế lái chỉnh điện", "Đèn pha"])
    ]
    index = BM25Index()
    index.rebuild([*twins, *others])
    results = BM25Retriever(index).search("pin cao áp")
    assert _ids(results) == ["fx-a-doc#a1b2c3d4#00000", "fx-b-doc#a1b2c3d4#00000"]
    assert results[0].score == results[1].score


@pytest.mark.parametrize("top_k", [1, 3])
def test_top_k_limits_results(retriever, top_k):
    assert len(retriever.search("bảo hành", top_k=top_k)) == top_k


def test_top_k_larger_than_matches_returns_only_matches(retriever):
    # Thuật ngữ giữ nguyên trong cả hai ngôn ngữ → khớp bản tiếng Việt và tiếng Anh
    results = retriever.search("AUTO HOLD", top_k=50)
    assert set(_ids(results)) == {MANUAL_AUTO_HOLD, MANUAL_AUTO_HOLD_EN}


@pytest.mark.parametrize("top_k", [0, -1])
def test_non_positive_top_k_returns_empty(retriever, top_k):
    assert retriever.search("bảo hành", top_k=top_k) == []


def test_doc_ids_filter(retriever):
    results = retriever.search("pin cao áp", top_k=10, filters=SearchFilter(doc_ids=[WARRANTY_DOC]))
    assert results
    assert all(r.chunk.doc_id == WARRANTY_DOC for r in results)
    assert [r.rank for r in results] == list(range(1, len(results) + 1))


@pytest.mark.parametrize("doc_ids", [[], ["fx-khong-ton-tai"]])
def test_doc_ids_without_match_returns_empty(retriever, doc_ids):
    assert retriever.search("pin cao áp", filters=SearchFilter(doc_ids=doc_ids)) == []


def test_metadata_filter_without_catalog_raises(retriever):
    with pytest.raises(RetrievalError):
        retriever.search("pin cao áp", filters=SearchFilter(model="VF 8", model_year=2024))


def test_metadata_filter_keeps_only_matching_documents():
    chunks = _load_chunks()
    documents = {c.doc_id: {"model": c.model, "model_year": c.model_year} for c in chunks}
    index = BM25Index()
    index.rebuild(chunks)
    model = next(c.model for c in chunks if c.model)
    results = BM25Retriever(index, documents).search("pin", filters=SearchFilter(model=model))
    assert results and all(r.chunk.model in (model, None) for r in results)


@pytest.mark.parametrize("query", ["", "   ", "?!..."])
def test_query_without_tokens_returns_empty(retriever, query):
    assert retriever.search(query) == []


def test_unknown_terms_return_empty(retriever):
    assert retriever.search("xyzzy qwerty") == []


def test_empty_index_returns_empty():
    assert BM25Retriever(BM25Index()).search("pin cao áp") == []


def test_vietnamese_with_diacritics(retriever):
    assert _ids(retriever.search("đèn cảnh báo pin cao áp"))[0] == MANUAL_HV_WARNING


def test_nfd_query_matches_nfc(retriever):
    query = "đèn cảnh báo pin cao áp"
    nfd = unicodedata.normalize("NFD", query)
    assert retriever.search(nfd) == retriever.search(query)


def test_english_query(retriever):
    results = retriever.search("recommended tire pressure", top_k=3)
    assert _ids(results)[0] == MANUAL_TIRE_PRESSURE_EN
    assert all(r.chunk.language == "en" for r in results)


def test_query_does_not_cross_languages(retriever):
    # Hạn chế đã biết của BM25: query tiếng Việt không khớp bản tiếng Anh cùng nội dung
    results = retriever.search("áp suất lốp khuyến nghị", top_k=50)
    assert results
    assert all(r.chunk.language == "vi" for r in results)


def _with_texts(*texts: str) -> BM25Retriever:
    base = _load_chunks()[: len(texts)]
    index = BM25Index()
    index.rebuild(c.model_copy(update={"text": t}) for c, t in zip(base, texts, strict=True))
    return BM25Retriever(index)


def test_match_with_zero_idf_is_returned():
    # 'pin' có trong đúng 1/2 chunk → IDF = 0 → điểm 0, nhưng chunk vẫn khớp
    retriever = _with_texts("pin cao áp", "đèn pha")
    results = retriever.search("pin")
    assert len(results) == 1
    assert results[0].score == 0.0
    assert results[0].chunk.text == "pin cao áp"


def test_match_with_negative_idf_is_returned():
    # Corpus 1 chunk → IDF âm
    results = _with_texts("pin cao áp").search("pin")
    assert len(results) == 1
    assert results[0].score < 0
