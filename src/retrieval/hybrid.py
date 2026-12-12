"""Kết hợp BM25 + Dense bằng RRF."""

from __future__ import annotations

from src.domain.documents import Chunk, RetrievalMethod, RetrievedChunk, SearchFilter
from src.domain.ports import Retriever


class HybridRRFRetriever:
    """Implement `Retriever`: Reciprocal Rank Fusion trên kết quả của các retriever con.

    score(chunk) = Σ 1 / (rrf_k + rank_m) qua các method có trả chunk đó; mỗi method lấy
    `candidates` kết quả đầu (contract: 50). Chỉ dùng thứ hạng, không dùng điểm gốc, nên
    gộp được điểm BM25 (không giới hạn) với cosine (-1..1).
    """

    method: RetrievalMethod = "hybrid_rrf"

    def __init__(self, retrievers: list[Retriever], rrf_k: int = 60, candidates: int = 50) -> None:
        self._retrievers = retrievers
        self.rrf_k = rrf_k
        self.candidates = candidates

    def search(
        self, query: str, top_k: int = 5, filters: SearchFilter | None = None
    ) -> list[RetrievedChunk]:
        if top_k <= 0:
            return []

        scores: dict[str, float] = {}
        chunks: dict[str, Chunk] = {}
        for retriever in self._retrievers:
            for hit in retriever.search(query, top_k=self.candidates, filters=filters):
                chunk_id = hit.chunk.chunk_id
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (self.rrf_k + hit.rank)
                chunks[chunk_id] = hit.chunk

        ranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))
        return [
            RetrievedChunk(chunk=chunks[chunk_id], rank=rank, score=score, method=self.method)
            for rank, (chunk_id, score) in enumerate(ranked[:top_k], start=1)
        ]
