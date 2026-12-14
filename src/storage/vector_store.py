"""Lưu và tìm vector trong pgvector (bảng `chunk_embeddings`)."""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.core.errors import RetrievalError
from src.domain.documents import Chunk
from src.storage.models import EMBEDDING_DIM, chunk_embeddings
from src.storage.models import chunks as chunks_table
from src.storage.repositories.documents import CHUNK_COLUMNS
from src.storage.tool_models import snapshot_documents

HNSW_EF_SEARCH = 100  # Ứng viên mỗi lượt quét index; cao hơn mặc định 40 cho recall sát quét đủ


class PgVectorStore:
    """Vector ở bảng `chunk_embeddings`, nội dung chunk join từ bảng `chunks` của Ingestion.

    Chunk phải được ingest trước khi `add`. `snapshot_id` giới hạn đọc/tìm trong các bộ chunk
    mà snapshot đó ghim; không truyền thì chỉ dùng để ghi và đọc theo `chunk_id`.
    score = 1 - cosine distance; thứ tự `order by distance, chunk_id` (câu SQL `<=>` của contract).
    """

    def __init__(
        self,
        sessions: sessionmaker[Session],
        *,
        snapshot_id: str | None = None,
        timeout_s: float | None = None,
    ) -> None:
        self._sessions = sessions
        self._snapshot_id = snapshot_id
        self._timeout_s = timeout_s

    def _set_timeout(self, session, **settings: str):
        """Đặt statement_timeout (nếu có) và các tham số khác trong MỘT câu lệnh: DB cloud cách
        mỗi lượt gọi ~70 ms nên không gửi từng set_config riêng."""
        if self._timeout_s is not None:
            settings["statement_timeout"] = str(max(1, int(self._timeout_s * 1000)))
        if settings:
            session.execute(select(*(func.set_config(k, v, True) for k, v in settings.items())))

    def _scoped(self, statement, model: str):
        joined = chunks_table.join(chunk_embeddings)
        statement = statement.where(chunk_embeddings.c.embedding_model == model)
        if self._snapshot_id is not None:
            members = snapshot_documents
            joined = joined.join(
                members,
                (members.c.doc_id == chunks_table.c.doc_id)
                & (members.c.set_key == chunks_table.c.set_key),
            )
            statement = statement.where(members.c.snapshot_id == self._snapshot_id)
        return statement.select_from(joined)

    def existing_ids(self, model: str) -> set[str]:
        with self._sessions() as session:
            self._set_timeout(session)
            return set(session.scalars(self._scoped(select(chunks_table.c.chunk_id), model)))

    def get_chunks(self, model: str, chunk_ids: set[str] | None = None) -> dict[str, Chunk]:
        """Chunk đã có vector của model; `chunk_ids`: chỉ các chunk này (không tải cả corpus)."""
        statement = self._scoped(select(*CHUNK_COLUMNS), model)
        if chunk_ids is not None:
            statement = statement.where(chunks_table.c.chunk_id.in_(chunk_ids))
        with self._sessions() as session:
            rows = session.execute(statement).mappings()
            return {row["chunk_id"]: Chunk.model_validate(dict(row)) for row in rows}

    def vectors_by_text(self, model: str, hashes: set[str]) -> dict[str, list[float]]:
        """Vector đã có của model cho các text_sha256 (ở bất kỳ bộ chunk/config nào)."""
        if not hashes:
            return {}
        statement = (
            select(chunks_table.c.text_sha256, chunk_embeddings.c.embedding)
            .select_from(chunks_table.join(chunk_embeddings))
            .where(
                chunk_embeddings.c.embedding_model == model,
                chunks_table.c.text_sha256.in_(hashes),
            )
            .distinct(chunks_table.c.text_sha256)
        )
        with self._sessions() as session:
            self._set_timeout(session)
            return {sha: vector.to_list() for sha, vector in session.execute(statement)}

    def add(self, model: str, items: list[tuple[Chunk, list[float]]]) -> None:
        """Upsert theo (chunk_id, model). Chunk trùng trong `items` thì lấy vector sau cùng."""
        rows = {
            chunk.chunk_id: {"chunk_id": chunk.chunk_id, "embedding_model": model, "embedding": v}
            for chunk, v in items
        }
        if not rows:
            return
        for row in rows.values():
            if len(row["embedding"]) != EMBEDDING_DIM:
                raise RetrievalError(
                    f"vector {len(row['embedding'])} chiều, cột embedding cần {EMBEDDING_DIM}"
                )
        statement = insert(chunk_embeddings)
        statement = statement.on_conflict_do_update(
            index_elements=[chunk_embeddings.c.chunk_id, chunk_embeddings.c.embedding_model],
            set_={"embedding": statement.excluded.embedding},
        )
        try:
            with self._sessions.begin() as session:
                session.execute(statement, list(rows.values()))
        except IntegrityError as e:
            raise RetrievalError("có chunk chưa nằm trong bảng chunks; chạy ingest trước") from e

    def delete_doc(self, doc_id: str) -> None:
        """Xóa vector của doc ở mọi model và mọi chunk config."""
        of_doc = select(chunks_table.c.chunk_id).where(chunks_table.c.doc_id == doc_id)
        with self._sessions.begin() as session:
            session.execute(delete(chunk_embeddings).where(chunk_embeddings.c.chunk_id.in_(of_doc)))

    def search(
        self, model: str, query: list[float], top_k: int, doc_ids: set[str] | None = None
    ) -> list[tuple[Chunk, float]]:
        if top_k <= 0 or doc_ids == set():
            return []
        distance = chunk_embeddings.c.embedding.cosine_distance(query)
        statement = self._scoped(select(*CHUNK_COLUMNS, (1 - distance).label("score")), model)
        if doc_ids is not None:
            statement = statement.where(chunks_table.c.doc_id.in_(doc_ids))
        # Chỉ sắp theo khoảng cách để dùng index HNSW; hoà điểm thì sắp theo chunk_id ở dưới
        statement = statement.order_by(distance).limit(top_k)
        with self._sessions() as session:
            # Index HNSW + lọc (model, snapshot, doc_ids): quét tiếp tới khi đủ top_k
            # thay vì trả thiếu; strict_order giữ đúng thứ tự khoảng cách (pgvector >= 0.8)
            self._set_timeout(
                session,
                **{"hnsw.iterative_scan": "strict_order", "hnsw.ef_search": str(HNSW_EF_SEARCH)},
            )
            rows = session.execute(statement).mappings().all()
        rows = sorted(rows, key=lambda row: (-row["score"], row["chunk_id"]))
        return [
            (Chunk.model_validate({k: row[k] for k in Chunk.model_fields}), float(row["score"]))
            for row in rows
        ]
