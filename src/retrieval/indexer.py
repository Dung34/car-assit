"""Embed chunk và ghi vào vector store."""

from __future__ import annotations

import logging

from src.core.errors import RetrievalError
from src.domain.documents import Chunk
from src.domain.ports import Embedder
from src.storage.repositories.documents import text_sha256
from src.storage.vector_store import PgVectorStore

logger = logging.getLogger(__name__)


class VectorIndexer:
    """Implement `Indexer` cho phía dense, upsert theo chunk_id.

    Chunk đã có embedding cùng model: text giống thì không gọi API, text khác thì embed lại.
    Metadata (vd. page_start) đọc thẳng từ bảng `chunks` nên không cần cập nhật ở đây.
    """

    def __init__(self, embedder: Embedder, store: PgVectorStore) -> None:
        self._embedder = embedder
        self._store = store

    def index(self, chunks: list[Chunk]) -> dict[str, int]:
        """Trả số chunk embed mới, chép vector cùng nội dung, và đã có vector."""
        model = self._embedder.model_name
        unique = {c.chunk_id: c for c in chunks}
        stored = self._store.get_chunks(model, set(unique))
        todo = [
            c
            for c in sorted(unique.values(), key=lambda c: c.chunk_id)
            if c.chunk_id not in stored or stored[c.chunk_id].text != c.text
        ]
        if not todo:
            logger.info("vector index: %d chunk đã có embedding, không gọi API", len(chunks))
            return {"embedded": 0, "copied": 0, "skipped": len(chunks)}
        # Bộ chunk mới (DATA.md §5) thường lặp lại phần lớn text cũ: chép vector theo nội dung
        hashes = {c.chunk_id: text_sha256(c.text) for c in todo}
        known = self._store.vectors_by_text(model, set(hashes.values()))
        copied = [(c, known[hashes[c.chunk_id]]) for c in todo if hashes[c.chunk_id] in known]
        todo = [c for c in todo if hashes[c.chunk_id] not in known]
        vectors = self._embedder.embed_documents([c.text for c in todo]) if todo else []
        # Số chiều do Embedder tự kiểm tra; ở đây chỉ chặn lệch số lượng trước khi ghi
        if len(vectors) != len(todo):
            raise RetrievalError(f"embedder trả {len(vectors)} vector cho {len(todo)} chunk")
        self._store.add(model, copied + list(zip(todo, vectors, strict=True)))
        counts = {
            "embedded": len(todo),
            "copied": len(copied),
            "skipped": len(chunks) - len(todo) - len(copied),
        }
        logger.info("vector index: %s", counts)
        return counts

    def delete_doc(self, doc_id: str) -> None:
        self._store.delete_doc(doc_id)
