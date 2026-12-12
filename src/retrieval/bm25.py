"""Truy vấn BM25."""

from __future__ import annotations

from src.domain.documents import RetrievalMethod, RetrievedChunk, SearchFilter
from src.indexing.bm25 import BM25Index
from src.retrieval.filters import allowed_doc_ids


class BM25Retriever:
    """Implement `Retriever`: lọc, xếp hạng và cắt top_k trên điểm của `BM25Index`."""

    method: RetrievalMethod = "bm25"

    def __init__(self, index: BM25Index) -> None:
        self._index = index

    def search(
        self, query: str, top_k: int = 5, filters: SearchFilter | None = None
    ) -> list[RetrievedChunk]:
        if top_k <= 0:
            return []

        scored = self._index.get_matches(query)
        allowed = allowed_doc_ids(filters, self.method)
        if allowed is not None:
            scored = [(c, s) for c, s in scored if c.doc_id in allowed]

        # Chỉ có chunk trùng token với query (query rỗng → không có); điểm có thể <= 0
        ranked = sorted(scored, key=lambda x: (-x[1], x[0].chunk_id))
        return [
            RetrievedChunk(chunk=c, rank=rank, score=s, method=self.method)
            for rank, (c, s) in enumerate(ranked[:top_k], start=1)
        ]
