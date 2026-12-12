"""Lưu và tìm vector: InMemoryVectorStore (numpy, file .npz) và PgVectorStore (pgvector)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol, runtime_checkable

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.core.errors import RetrievalError
from src.domain.documents import Chunk
from src.storage.models import EMBEDDING_DIM, chunk_embeddings
from src.storage.models import chunks as chunks_table


@runtime_checkable
class VectorStore(Protocol):
    """Khóa là (chunk_id, embedding_model), giống bảng `chunk_embeddings` trong contract."""

    def existing_ids(self, model: str) -> set[str]: ...

    def get_chunks(self, model: str) -> dict[str, Chunk]: ...

    def add(self, model: str, items: list[tuple[Chunk, list[float]]]) -> None: ...

    def update_chunks(self, model: str, chunks: list[Chunk]) -> None: ...

    def retain(self, model: str, chunk_ids: set[str]) -> None: ...

    def delete_doc(self, doc_id: str) -> None: ...

    def search(
        self, model: str, query: list[float], top_k: int, doc_ids: set[str] | None = None
    ) -> list[tuple[Chunk, float]]: ...


class InMemoryVectorStore:
    """Cosine similarity bằng numpy; kết quả giống câu SQL `<=>` của contract.

    score = 1 - cosine distance = cosine similarity; sắp (-score, chunk_id) như
    `order by distance, chunk_id`. Vector được chuẩn hóa (độ dài 1) khi thêm vào.
    """

    def __init__(self) -> None:
        self._rows: dict[str, dict[str, tuple[Chunk, np.ndarray]]] = {}

    def existing_ids(self, model: str) -> set[str]:
        return set(self._rows.get(model, {}))

    def get_chunks(self, model: str) -> dict[str, Chunk]:
        return {chunk_id: c for chunk_id, (c, _) in self._rows.get(model, {}).items()}

    def add(self, model: str, items: list[tuple[Chunk, list[float]]]) -> None:
        """Upsert theo chunk_id: chunk đã có thì ghi đè cả chunk lẫn vector."""
        rows = self._rows.setdefault(model, {})
        for chunk, vector in items:
            rows[chunk.chunk_id] = (chunk, _unit(vector))

    def update_chunks(self, model: str, chunks: list[Chunk]) -> None:
        """Thay metadata chunk, giữ vector cũ. Chunk chưa có embedding thì bỏ qua."""
        rows = self._rows.get(model, {})
        for chunk in chunks:
            if chunk.chunk_id in rows:
                rows[chunk.chunk_id] = (chunk, rows[chunk.chunk_id][1])

    def retain(self, model: str, chunk_ids: set[str]) -> None:
        """Xóa embedding của chunk không còn trong `chunk_ids` (snapshot chunk hiện tại)."""
        rows = self._rows.get(model, {})
        for chunk_id in [k for k in rows if k not in chunk_ids]:
            del rows[chunk_id]

    def delete_doc(self, doc_id: str) -> None:
        for rows in self._rows.values():
            for chunk_id in [k for k, (c, _) in rows.items() if c.doc_id == doc_id]:
                del rows[chunk_id]

    def search(
        self, model: str, query: list[float], top_k: int, doc_ids: set[str] | None = None
    ) -> list[tuple[Chunk, float]]:
        if top_k <= 0:
            return []
        rows = [
            (c, v)
            for c, v in self._rows.get(model, {}).values()
            if doc_ids is None or c.doc_id in doc_ids
        ]
        if not rows:
            return []
        scores = np.stack([v for _, v in rows]) @ _unit(query)
        ranked = sorted(
            ((c, float(s)) for (c, _), s in zip(rows, scores, strict=True)),
            key=lambda x: (-x[1], x[0].chunk_id),
        )
        return ranked[:top_k]

    def save(self, path: Path) -> None:
        """Ghi ra .npz (không dùng pickle). Ghi file tạm rồi đổi tên để không hỏng file cũ."""
        arrays: dict[str, np.ndarray] = {}
        non_empty = sorted((m, rows) for m, rows in self._rows.items() if rows)
        for i, (model, rows) in enumerate(non_empty):
            arrays[f"m{i}_model"] = np.array(model)
            arrays[f"m{i}_chunks"] = np.array([c.model_dump_json() for c, _ in rows.values()])
            arrays[f"m{i}_vectors"] = np.stack([v for _, v in rows.values()])
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with tmp.open("wb") as f:
            np.savez(f, **arrays)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: Path) -> InMemoryVectorStore:
        store = cls()
        with np.load(path, allow_pickle=False) as data:
            i = 0
            while f"m{i}_model" in data:
                model = str(data[f"m{i}_model"])
                chunks = [Chunk.model_validate_json(s) for s in data[f"m{i}_chunks"]]
                vectors = data[f"m{i}_vectors"]
                store._rows[model] = {
                    c.chunk_id: (c, v) for c, v in zip(chunks, vectors, strict=True)
                }
                i += 1
        return store


class PgVectorStore:
    """Vector ở bảng `chunk_embeddings`, nội dung chunk join từ bảng `chunks` của Ingestion.

    Chunk phải được ingest trước khi `add`. `chunk_config_hash` giới hạn đọc/tìm/retain trong
    một bộ chunk: vector của config khác vẫn giữ (đổi lại config không phải embed lại) nhưng
    không lẫn vào kết quả. Score và thứ tự giống InMemoryVectorStore (câu SQL `<=>` của contract).
    """

    def __init__(
        self, sessions: sessionmaker[Session], *, chunk_config_hash: str | None = None
    ) -> None:
        self._sessions = sessions
        self._chunk_config_hash = chunk_config_hash

    def _scoped(self, statement, model: str):
        statement = statement.select_from(chunks_table.join(chunk_embeddings)).where(
            chunk_embeddings.c.embedding_model == model
        )
        if self._chunk_config_hash is not None:
            statement = statement.where(chunks_table.c.chunk_config_hash == self._chunk_config_hash)
        return statement

    def existing_ids(self, model: str) -> set[str]:
        with self._sessions() as session:
            return set(session.scalars(self._scoped(select(chunks_table.c.chunk_id), model)))

    def get_chunks(self, model: str) -> dict[str, Chunk]:
        with self._sessions() as session:
            rows = session.execute(self._scoped(select(chunks_table), model)).mappings()
            return {row["chunk_id"]: Chunk.model_validate(dict(row)) for row in rows}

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

    def update_chunks(self, model: str, chunks: list[Chunk]) -> None:
        """Không làm gì: metadata chunk đọc thẳng từ bảng `chunks`, không có bản sao."""

    def retain(self, model: str, chunk_ids: set[str]) -> None:
        statement = delete(chunk_embeddings).where(
            chunk_embeddings.c.embedding_model == model,
            chunk_embeddings.c.chunk_id.not_in(chunk_ids),
        )
        if self._chunk_config_hash is not None:
            in_scope = select(chunks_table.c.chunk_id).where(
                chunks_table.c.chunk_config_hash == self._chunk_config_hash
            )
            statement = statement.where(chunk_embeddings.c.chunk_id.in_(in_scope))
        with self._sessions.begin() as session:
            session.execute(statement)

    def delete_doc(self, doc_id: str) -> None:
        """Xóa vector của doc ở mọi model và mọi chunk config, như InMemoryVectorStore."""
        of_doc = select(chunks_table.c.chunk_id).where(chunks_table.c.doc_id == doc_id)
        with self._sessions.begin() as session:
            session.execute(delete(chunk_embeddings).where(chunk_embeddings.c.chunk_id.in_(of_doc)))

    def search(
        self, model: str, query: list[float], top_k: int, doc_ids: set[str] | None = None
    ) -> list[tuple[Chunk, float]]:
        if top_k <= 0 or doc_ids == set():
            return []
        distance = chunk_embeddings.c.embedding.cosine_distance(query)
        statement = self._scoped(select(chunks_table, (1 - distance).label("score")), model)
        if doc_ids is not None:
            statement = statement.where(chunks_table.c.doc_id.in_(doc_ids))
        statement = statement.order_by(distance, chunks_table.c.chunk_id).limit(top_k)
        with self._sessions() as session:
            rows = session.execute(statement).mappings().all()
        columns = [c.name for c in chunks_table.columns]
        return [
            (Chunk.model_validate({k: row[k] for k in columns}), float(row["score"]))
            for row in rows
        ]


def _unit(vector: list[float] | np.ndarray) -> np.ndarray:
    v = np.asarray(vector, dtype=np.float32)
    norm = np.linalg.norm(v)
    return v / norm if norm > 0 else v
