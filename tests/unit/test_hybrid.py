import pytest

from src.core.errors import RetrievalError
from src.domain.documents import RetrievedChunk, SearchFilter
from src.domain.ports import Retriever
from src.retrieval.bm25 import BM25Index, BM25Retriever
from src.retrieval.dense import DenseRetriever
from src.retrieval.hybrid import HybridRRFRetriever
from src.retrieval.indexer import VectorIndexer
from tests.unit.fakes import FakeEmbedder, FakeVectorStore, load_chunks

CHUNKS = {c.chunk_id: c for c in load_chunks()}
IDS = sorted(CHUNKS)
A, B, C, D = IDS[0], IDS[1], IDS[2], IDS[3]


class StubRetriever:
    """Trả danh sách chunk_id cố định theo thứ tự; ghi lại tham số được gọi."""

    def __init__(self, ranked_ids: list[str], method: str = "bm25") -> None:
        self.ranked_ids = ranked_ids
        self.method = method
        self.calls: list[tuple[str, int, SearchFilter | None]] = []

    def search(self, query, top_k=5, filters=None):
        self.calls.append((query, top_k, filters))
        return [
            RetrievedChunk(chunk=CHUNKS[cid], rank=i, score=1.0 / i, method=self.method)
            for i, cid in enumerate(self.ranked_ids[:top_k], start=1)
        ]


def test_implements_retriever_protocol():
    assert isinstance(HybridRRFRetriever([]), Retriever)


def test_rrf_scores_match_hand_calculation():
    # Method 1: A, B, C   Method 2: B, D   (rrf_k = 60)
    #   A = 1/61          B = 1/62 + 1/61   C = 1/63   D = 1/62
    hybrid = HybridRRFRetriever([StubRetriever([A, B, C]), StubRetriever([B, D])], rrf_k=60)
    results = hybrid.search("q", top_k=10)
    assert [r.chunk.chunk_id for r in results] == [B, A, D, C]
    expected = [1 / 62 + 1 / 61, 1 / 61, 1 / 62, 1 / 63]
    assert [r.score for r in results] == pytest.approx(expected)
    assert [r.rank for r in results] == [1, 2, 3, 4]
    assert all(r.method == "hybrid_rrf" for r in results)


def test_rrf_k_changes_scores():
    hybrid = HybridRRFRetriever([StubRetriever([A])], rrf_k=10)
    assert hybrid.search("q")[0].score == pytest.approx(1 / 11)


def test_tie_broken_by_chunk_id():
    # A đứng đầu method 1, C đứng đầu method 2 → cùng 1/61
    hybrid = HybridRRFRetriever([StubRetriever([C]), StubRetriever([A])])
    assert [r.chunk.chunk_id for r in hybrid.search("q")] == [A, C]


def test_requests_candidates_and_passes_filters():
    stubs = [StubRetriever([A]), StubRetriever([B])]
    filters = SearchFilter(doc_ids=[CHUNKS[A].doc_id])
    HybridRRFRetriever(stubs, candidates=50).search("pin", top_k=3, filters=filters)
    assert all(s.calls == [("pin", 50, filters)] for s in stubs)


def test_top_k_cuts_after_fusion():
    hybrid = HybridRRFRetriever([StubRetriever([A, B, C]), StubRetriever([D, C])])
    assert len(hybrid.search("q", top_k=2)) == 2


@pytest.mark.parametrize("top_k", [0, -1])
def test_non_positive_top_k_returns_empty_without_calls(top_k):
    stub = StubRetriever([A])
    assert HybridRRFRetriever([stub]).search("q", top_k=top_k) == []
    assert stub.calls == []


def test_no_hits_returns_empty():
    assert HybridRRFRetriever([StubRetriever([]), StubRetriever([])]).search("q") == []


def test_with_real_bm25_and_dense():
    chunks = load_chunks()
    index = BM25Index()
    index.rebuild(chunks)
    embedder = FakeEmbedder()
    store = FakeVectorStore()
    VectorIndexer(embedder, store).index(chunks)
    hybrid = HybridRRFRetriever([BM25Retriever(index), DenseRetriever(embedder, store)])

    results = hybrid.search("AUTO HOLD", top_k=2)
    assert {r.chunk.chunk_id for r in results} == {
        "fx-vf6-2025-manual-vi#a1b2c3d4#00004",
        "fx-vf6-2025-manual-en#a1b2c3d4#00004",
    }
    # Dense trả mọi chunk nên hybrid vẫn có kết quả dù BM25 rỗng
    assert len(hybrid.search("xyzzy", top_k=5)) == 5


class FailingRetriever:
    method = "dense"

    def search(self, query, top_k=5, filters=None):
        raise RetrievalError("embedding thất bại")


def test_failed_method_falls_back_to_the_others():
    hybrid = HybridRRFRetriever([StubRetriever([C, A]), FailingRetriever()])
    assert [r.chunk.chunk_id for r in hybrid.search("q", top_k=5)] == [C, A]
    with pytest.raises(RetrievalError):
        HybridRRFRetriever([FailingRetriever(), FailingRetriever()]).search("q")
