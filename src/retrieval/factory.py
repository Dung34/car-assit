"""Dựng retriever từ một snapshot (đọc từ DB hoặc từ processed/): dùng chung cho API và eval."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from src.core.config import RetrievalConfig, Settings, load_retrieval_config
from src.core.errors import RetrievalError
from src.domain.documents import RetrievalMethod
from src.domain.ports import Retriever
from src.retrieval.bm25 import BM25Index, BM25Retriever
from src.retrieval.dense import DenseRetriever
from src.retrieval.embedder import CachingEmbedder, make_embedder
from src.retrieval.hybrid import HybridRRFRetriever
from src.retrieval.runfile import Snapshot, load_snapshot
from src.storage.db import make_engine, make_session_factory
from src.storage.vector_store import PgVectorStore


@dataclass
class Retrievers:
    """Retriever theo method của một snapshot. Đóng (`close` hoặc `with`) để trả kết nối DB.

    App chạy lâu (API) giữ một instance từ lúc khởi động tới lúc tắt; không dựng lại mỗi request.
    """

    snapshot_id: str | None
    config: RetrievalConfig
    by_method: dict[RetrievalMethod, Retriever]
    # doc_id → metadata tài liệu của snapshot (title, source_uri, phiên bản…) cho lọc và citation
    documents: dict[str, dict] = field(default_factory=dict)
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
) -> Retrievers:
    """Dựng BM25 (RAM), và dense + hybrid_rrf nếu `methods` cần. Chỉ đọc: không embed chunk,
    không ghi DB (vector do `scripts.build_index` tạo trước).

    Mặc định: config từ `settings.config_path`, snapshot từ `settings.data_dir/processed`,
    methods theo config. Chỉ BM25 thì không cần DB.
    """
    config = config or load_retrieval_config(settings.config_path)
    snapshot = snapshot or load_snapshot(settings.data_dir / "processed")
    wanted = set(methods or config.methods)

    index = BM25Index()
    index.rebuild(snapshot.chunks)
    by_method: dict[RetrievalMethod, Retriever] = {"bm25": BM25Retriever(index, snapshot.documents)}
    retrievers = Retrievers(snapshot.snapshot_id, config, by_method, snapshot.documents)
    if not {"dense", "hybrid_rrf"} & wanted:
        return retrievers

    if not settings.database_url:
        raise RetrievalError("dense cần DATABASE_URL trong .env (vector lưu ở pgvector)")
    try:
        embedder = CachingEmbedder(make_embedder(settings))
        retrievers._engine = make_engine(settings.database_url)
        store = _pg_store(make_session_factory(retrievers._engine), embedder.model_name, snapshot)
    except BaseException:
        retrievers.close()
        raise
    by_method["dense"] = DenseRetriever(embedder, store, snapshot.documents)
    by_method["hybrid_rrf"] = HybridRRFRetriever(
        [by_method["bm25"], by_method["dense"]],
        rrf_k=config.rrf_k,
        candidates=config.candidates,
    )
    return retrievers


def _pg_store(sessions: sessionmaker[Session], model: str, snapshot: Snapshot) -> PgVectorStore:
    """Kiểm tra mọi chunk của snapshot đã có vector, không embed gì thêm."""
    store = PgVectorStore(sessions, snapshot_id=snapshot.snapshot_id)
    if missing := {c.chunk_id for c in snapshot.chunks} - store.existing_ids(model):
        raise RetrievalError(
            f"{len(missing)} chunk của snapshot {snapshot.snapshot_id} chưa có vector {model}; "
            "chạy scripts.build_index"
        )
    return store
