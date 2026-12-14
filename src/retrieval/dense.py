"""Truy vấn dense: embed query rồi tìm theo cosine trong vector store."""

from __future__ import annotations

from src.domain.documents import RetrievalMethod, RetrievedChunk, SearchFilter
from src.domain.ports import Embedder
from src.retrieval.filters import DocumentCatalog, allowed_doc_ids
from src.storage.vector_store import PgVectorStore


class DenseRetriever:
    """Implement `Retriever`. Không đặt ngưỡng điểm: luôn trả tối đa top_k chunk gần nhất."""

    method: RetrievalMethod = "dense"

    def __init__(
        self,
        embedder: Embedder,
        store: PgVectorStore,
        documents: DocumentCatalog | None = None,
    ) -> None:
        self._embedder = embedder
        self._store = store
        self._documents = documents

    def search(
        self, query: str, top_k: int = 5, filters: SearchFilter | None = None
    ) -> list[RetrievedChunk]:
        allowed = allowed_doc_ids(filters, self._documents)
        # Trả rỗng sớm để không tốn một lần gọi API embed
        if top_k <= 0 or not query.strip() or allowed == set():
            return []

        vector = self._embedder.embed_query(query)
        hits = self._store.search(self._embedder.model_name, vector, top_k, allowed)
        return [
            RetrievedChunk(chunk=c, rank=rank, score=s, method=self.method)
            for rank, (c, s) in enumerate(hits, start=1)
        ]
