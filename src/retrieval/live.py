"""Retriever của snapshot đang phục vụ, đọc chunk thẳng từ DB (không qua processed/)."""

from __future__ import annotations

import threading

from src.core.config import Settings, load_retrieval_config
from src.domain.documents import RetrievalMethod, RetrievedChunk
from src.domain.ports import Retriever
from src.retrieval.factory import Retrievers, load_retrievers
from src.retrieval.runfile import Snapshot
from src.storage.repositories.snapshots import SnapshotStore, snapshot_entries

METHODS: tuple[RetrievalMethod, ...] = ("bm25", "dense", "hybrid_rrf")


class LiveRetrievers:
    """Giữ retriever của một snapshot; `at` nạp lại khi request dùng snapshot khác.

    Request lấy `snapshot_id` từ context tool (snapshot active lúc bắt đầu), nên tìm tài liệu
    và tool bảng trong cùng request đọc cùng một snapshot; kích hoạt snapshot mới thì request
    sau tự nạp lại.
    """

    def __init__(self, settings: Settings, snapshots: SnapshotStore) -> None:
        self._settings = settings
        self._snapshots = snapshots
        self._lock = threading.Lock()
        self._current: Retrievers | None = None

    def at(self, snapshot_id: str | None) -> Retrievers:
        with self._lock:
            if self._current is None or self._current.snapshot_id != snapshot_id:
                old, self._current = self._current, self._load(snapshot_id)
                if old is not None:
                    old.close()
            return self._current

    def active(self) -> Retrievers:
        return self.at(self._snapshots.active_id())

    def __getitem__(self, method: RetrievalMethod) -> Retriever:
        return self.active()[method]

    def _load(self, snapshot_id: str | None) -> Retrievers:
        config = load_retrieval_config(self._settings.config_path)
        documents, chunks, versions = (
            self._snapshots.contents(snapshot_id) if snapshot_id else ([], [], {})
        )
        if not documents:
            empty = {m: _EmptyRetriever(m) for m in METHODS}
            return Retrievers(snapshot_id, config, empty)
        snapshot = Snapshot(snapshot_id, chunks, snapshot_entries(documents, versions))
        return load_retrievers(self._settings, config=config, snapshot=snapshot)


class _EmptyRetriever:
    def __init__(self, method: RetrievalMethod) -> None:
        self.method = method

    def search(self, query, top_k=5, filters=None) -> list[RetrievedChunk]:
        return []
