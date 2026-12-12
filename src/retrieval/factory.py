"""Dựng retriever từ snapshot Ingestion export: dùng chung cho CLI, Generation và API."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from src.core.config import RetrievalConfig, Settings, load_retrieval_config
from src.core.errors import RetrievalError
from src.domain.documents import Chunk, RetrievalMethod
from src.domain.ports import Embedder, Retriever
from src.indexing.bm25 import BM25Index
from src.indexing.vector import VectorIndexer
from src.indexing.vector_store import InMemoryVectorStore, PgVectorStore, VectorStore
from src.retrieval.bm25 import BM25Retriever
from src.retrieval.dense import DenseRetriever
from src.retrieval.embedder import CachingEmbedder, make_embedder
from src.retrieval.hybrid import HybridRRFRetriever
from src.retrieval.runfile import Snapshot, load_snapshot
from src.storage.db import make_engine, make_session_factory

VectorStoreKind = Literal["file", "pg"]


@dataclass
class Retrievers:
    """Retriever theo method của một snapshot. Đóng (`close` hoặc `with`) để trả kết nối DB.

    App chạy lâu (API) giữ một instance từ lúc khởi động tới lúc tắt; không dựng lại mỗi request.
    """

    snapshot_id: str
    config: RetrievalConfig
    by_method: dict[RetrievalMethod, Retriever]
    _engine: Engine | None = field(default=None, repr=False)

    def __getitem__(self, method: RetrievalMethod) -> Retriever:
        if method not in self.by_method:
            raise KeyError(f"chưa dựng method {method!r}; truyền vào `methods` khi load")
        return self.by_method[method]

    def close(self) -> None:
        if self._engine is not None:
            self._engine.dispose()
            self._engine = None

    def __enter__(self) -> Retrievers:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def load_retrievers(
    settings: Settings,
    *,
    config: RetrievalConfig | None = None,
    snapshot: Snapshot | None = None,
    methods: Iterable[RetrievalMethod] | None = None,
    vector_store: VectorStoreKind = "pg",
    embeddings_cache: Path | None = None,
) -> Retrievers:
    """Dựng BM25 (RAM), và dense + hybrid_rrf nếu `methods` cần.

    Mặc định: config từ `settings.config_path`, snapshot từ `settings.data_dir/processed`,
    methods theo config, vector ở pgvector. Chunk snapshot chưa có vector được embed khi load
    (thường đã có sẵn sau `scripts.build_index`).
    """
    config = config or load_retrieval_config(settings.config_path)
    snapshot = snapshot or load_snapshot(settings.data_dir / "processed")
    wanted = set(methods or config.methods)

    index = BM25Index()
    index.rebuild(snapshot.chunks)
    by_method: dict[RetrievalMethod, Retriever] = {"bm25": BM25Retriever(index)}
    retrievers = Retrievers(snapshot.snapshot_id, config, by_method)
    if not {"dense", "hybrid_rrf"} & wanted:
        return retrievers

    try:
        embedder = CachingEmbedder(make_embedder(settings))
        store: VectorStore
        if vector_store == "pg":
            if not settings.database_url:
                raise RetrievalError("vector store pg cần DATABASE_URL trong .env")
            retrievers._engine = make_engine(settings.database_url)
            sessions = make_session_factory(retrievers._engine)
            store = _pg_store(sessions, embedder, snapshot)
        else:
            cache = embeddings_cache or settings.data_dir / "indexes" / "embeddings.npz"
            store = _file_store(embedder, snapshot.chunks, cache)
    except BaseException:
        retrievers.close()
        raise
    by_method["dense"] = DenseRetriever(embedder, store)
    by_method["hybrid_rrf"] = HybridRRFRetriever(
        [by_method["bm25"], by_method["dense"]],
        rrf_k=config.rrf_k,
        candidates=config.candidates,
    )
    return retrievers


def _pg_store(
    sessions: sessionmaker[Session], embedder: Embedder, snapshot: Snapshot
) -> PgVectorStore:
    """Embed chunk snapshot còn thiếu vào pgvector; chặn DB có chunk ngoài snapshot."""
    hashes = {c.chunk_config_hash for c in snapshot.chunks}
    if len(hashes) != 1:
        raise RetrievalError(f"snapshot gồm {len(hashes)} chunk config, cần đúng 1")
    store = PgVectorStore(sessions, chunk_config_hash=hashes.pop())
    VectorIndexer(embedder, store).index(snapshot.chunks)
    # Doc ingest + build_index sau lần export sẽ lọt vào dense mà BM25 không thấy
    extra = store.existing_ids(embedder.model_name) - {c.chunk_id for c in snapshot.chunks}
    if extra:
        raise RetrievalError(
            f"DB có {len(extra)} chunk đã embed ngoài snapshot {snapshot.snapshot_id}; "
            "export lại snapshot"
        )
    return store


def _file_store(embedder: Embedder, chunks: list[Chunk], cache: Path) -> InMemoryVectorStore:
    store = InMemoryVectorStore.load(cache) if cache.exists() else InMemoryVectorStore()
    # Cache có thể còn chunk của lần chạy trước (chunk config cũ, doc đã xóa)
    store.retain(embedder.model_name, {c.chunk_id for c in chunks})
    VectorIndexer(embedder, store).index(chunks)
    store.save(cache)
    return store
