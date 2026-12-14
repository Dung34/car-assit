"""BM25: index trong RAM dựng từ chunk của snapshot, và retriever lọc/xếp hạng trên index."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from rank_bm25 import BM25Okapi

from src.domain.documents import Chunk, RetrievalMethod, RetrievedChunk, SearchFilter
from src.retrieval.filters import DocumentCatalog, allowed_doc_ids
from src.retrieval.tokenize import bm25_terms


@dataclass(frozen=True)
class _Snapshot:
    chunks: tuple[Chunk, ...]
    tokens: tuple[frozenset[str], ...]  # Token của từng chunk, cùng thứ tự với `chunks`
    bm25: BM25Okapi | None  # None khi chưa có chunk nào có token


class BM25Index:
    """Implement `Indexer` cho phía BM25.

    Mỗi lần build tạo snapshot mới rồi mới gán vào `self._snap`, nên request đang search
    vẫn đọc snapshot cũ trọn vẹn, không thấy index build dở.
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._snap = _Snapshot(chunks=(), tokens=(), bm25=None)

    def __len__(self) -> int:
        return len(self._snap.chunks)

    @property
    def chunks(self) -> tuple[Chunk, ...]:
        return self._snap.chunks

    def rebuild(self, chunks: Iterable[Chunk]) -> None:
        """Thay toàn bộ index bằng chunk của một snapshot."""
        by_id = {c.chunk_id: c for c in chunks}
        self._snap = self._build(by_id.values())

    def index(self, chunks: list[Chunk]) -> None:
        """Upsert theo `chunk_id` rồi build lại."""
        by_id = {c.chunk_id: c for c in self._snap.chunks}
        by_id.update((c.chunk_id, c) for c in chunks)
        self._snap = self._build(by_id.values())

    def delete_doc(self, doc_id: str) -> None:
        self._snap = self._build(c for c in self._snap.chunks if c.doc_id != doc_id)

    def get_scores(self, query: str) -> list[tuple[Chunk, float]]:
        """Điểm BM25 của mọi chunk, theo thứ tự `chunk_id`. Lọc, xếp hạng do retriever làm."""
        return _scores(self._snap, bm25_terms(query))

    def get_matches(self, query: str) -> list[tuple[Chunk, float]]:
        """Như `get_scores` nhưng chỉ giữ chunk có ít nhất một token trùng với query.

        Không lọc theo điểm: IDF của rank_bm25 bằng 0 khi token có trong đúng N/2 chunk
        và âm khi có trong hơn nửa corpus, nên chunk khớp thật vẫn có thể có điểm <= 0.
        """
        snap = self._snap
        query_tokens = bm25_terms(query)
        wanted = set(query_tokens)
        return [
            (c, s)
            for (c, s), tokens in zip(_scores(snap, query_tokens), snap.tokens, strict=True)
            if wanted & tokens
        ]

    def idf(self, token: str) -> float:
        """IDF của một token đã tokenize, 0.0 nếu không có trong corpus. Dùng để debug điểm."""
        bm25 = self._snap.bm25
        return 0.0 if bm25 is None else float(bm25.idf.get(token, 0.0))

    def _build(self, chunks: Iterable[Chunk]) -> _Snapshot:
        ordered = tuple(sorted(chunks, key=lambda c: c.chunk_id))
        corpus = [bm25_terms(c.text) for c in ordered]
        tokens = tuple(frozenset(t) for t in corpus)
        # BM25Okapi chia cho độ dài trung bình: corpus rỗng hoặc toàn chunk không token sẽ lỗi.
        if not any(corpus):
            return _Snapshot(chunks=ordered, tokens=tokens, bm25=None)
        bm25 = BM25Okapi(corpus, k1=self.k1, b=self.b)
        return _Snapshot(chunks=ordered, tokens=tokens, bm25=bm25)


def _scores(snap: _Snapshot, tokens: list[str]) -> list[tuple[Chunk, float]]:
    if snap.bm25 is None or not tokens:
        return [(c, 0.0) for c in snap.chunks]
    scores = snap.bm25.get_scores(tokens)
    return [(c, float(s)) for c, s in zip(snap.chunks, scores, strict=True)]


class BM25Retriever:
    """Implement `Retriever`: lọc, xếp hạng và cắt top_k trên điểm của `BM25Index`."""

    method: RetrievalMethod = "bm25"

    def __init__(self, index: BM25Index, documents: DocumentCatalog | None = None) -> None:
        self._index = index
        self._documents = documents

    def search(
        self, query: str, top_k: int = 5, filters: SearchFilter | None = None
    ) -> list[RetrievedChunk]:
        if top_k <= 0:
            return []

        scored = self._index.get_matches(query)
        allowed = allowed_doc_ids(filters, self._documents)
        if allowed is not None:
            scored = [(c, s) for c, s in scored if c.doc_id in allowed]

        # Chỉ có chunk trùng token với query (query rỗng → không có); điểm có thể <= 0
        ranked = sorted(scored, key=lambda x: (-x[1], x[0].chunk_id))
        return [
            RetrievedChunk(chunk=c, rank=rank, score=s, method=self.method)
            for rank, (c, s) in enumerate(ranked[:top_k], start=1)
        ]
