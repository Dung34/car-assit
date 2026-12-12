import logging

import pytest

from src.domain.documents import SearchFilter
from src.domain.ports import Retriever
from src.indexing.vector import VectorIndexer
from src.indexing.vector_store import InMemoryVectorStore
from src.retrieval.dense import DenseRetriever
from tests.unit.fakes import FakeEmbedder, load_chunks

WARRANTY_DOC = "fx-vf6-warranty-vi"
AUTO_HOLD = {"fx-vf6-2025-manual-vi#a1b2c3d4#00004", "fx-vf6-2025-manual-en#a1b2c3d4#00004"}


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
def retriever(embedder) -> DenseRetriever:
    store = InMemoryVectorStore()
    VectorIndexer(embedder, store).index(load_chunks())
    embedder.calls.clear()
    return DenseRetriever(embedder, store)


def _ids(results) -> list[str]:
    return [r.chunk.chunk_id for r in results]


def test_implements_retriever_protocol(retriever):
    assert isinstance(retriever, Retriever)


def test_results_follow_contract(retriever):
    results = retriever.search("áp suất lốp", top_k=10)
    assert [r.rank for r in results] == list(range(1, 11))
    assert len(set(_ids(results))) == 10
    assert all(r.method == "dense" for r in results)
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True)


def test_always_returns_top_k_without_score_threshold(retriever):
    # Khác BM25: dense không bỏ chunk điểm thấp
    assert len(retriever.search("xyzzy qwerty", top_k=7)) == 7
    assert len(retriever.search("pin", top_k=100)) == len(load_chunks())


def test_semantic_neighbors_rank_first(retriever):
    assert set(_ids(retriever.search("AUTO HOLD", top_k=2))) == AUTO_HOLD


def test_deterministic(retriever):
    query = "Pin cao áp được bảo hành bao lâu?"
    assert retriever.search(query, top_k=10) == retriever.search(query, top_k=10)


@pytest.mark.parametrize("top_k", [0, -1])
def test_non_positive_top_k_returns_empty_without_api_call(retriever, embedder, top_k):
    assert retriever.search("pin", top_k=top_k) == []
    assert embedder.calls == []


@pytest.mark.parametrize("query", ["", "   "])
def test_empty_query_returns_empty_without_api_call(retriever, embedder, query):
    assert retriever.search(query) == []
    assert embedder.calls == []


def test_doc_ids_filter(retriever):
    results = retriever.search("pin", top_k=10, filters=SearchFilter(doc_ids=[WARRANTY_DOC]))
    assert len(results) == 4
    assert all(r.chunk.doc_id == WARRANTY_DOC for r in results)


def test_empty_doc_ids_returns_empty_without_api_call(retriever, embedder):
    assert retriever.search("pin", filters=SearchFilter(doc_ids=[])) == []
    assert embedder.calls == []


def test_unknown_doc_id_returns_empty(retriever):
    assert retriever.search("pin", filters=SearchFilter(doc_ids=["fx-khong-ton-tai"])) == []


def test_unsupported_filter_logs_warning_and_is_ignored(retriever, caplog):
    with caplog.at_level(logging.WARNING, logger="src.retrieval.filters"):
        filtered = retriever.search("pin cao áp", filters=SearchFilter(model="VF 8"))
    assert filtered == retriever.search("pin cao áp")
    assert "dense" in caplog.text and "model" in caplog.text


def test_empty_store_returns_empty():
    assert DenseRetriever(FakeEmbedder(), InMemoryVectorStore()).search("pin") == []
