"""Composition dùng chung cho API và CLI: ngữ cảnh snapshot, không nạp dataset mỗi request.

Mỗi request chỉ một truy vấn lấy (snapshot_id, catalog). Tool bảng đọc SQL qua `queries`;
`search_docs` dùng retriever đang phục vụ (`live`, kèm `rerank`), không dựng lại index.
"""

import time
import uuid

from src.core.config import load_tools_config
from src.domain.tools import ToolContext
from src.storage.repositories.locations import LocationQueries
from src.storage.repositories.traces import TraceStore
from src.storage.repositories.vehicle_queries import VehicleQueries
from src.tools.registry import build_registry


class ToolRuntime:
    def __init__(self, settings, sessions, live=None, rerank=None):
        self.settings = settings
        self.sessions = sessions
        self.config = load_tools_config(settings.config_path)
        self.traces = TraceStore(sessions)
        self.queries = VehicleQueries(sessions, timeout_ms=int(self.config.tool_timeout_s * 1000))
        self.registry = build_registry(live, LocationQueries(sessions), rerank)

    def context(
        self,
        *,
        question="",
        session_id=None,
        request_id=None,
        method="hybrid_rrf",
        top_k=5,
        filters=None,
        snapshot_id=None,
        timeout_s=None,
    ):
        started = time.monotonic()
        snapshot = self.queries.snapshot(snapshot_id)
        pinned = snapshot["snapshot_id"] if snapshot else None
        catalog = snapshot["catalog"] if snapshot else []

        return ToolContext(
            trace_id=str(uuid.uuid4()),
            session_id=session_id or str(uuid.uuid4()),
            request_id=request_id or str(uuid.uuid4()),
            snapshot_id=pinned,
            catalog=catalog,
            queries=self.queries,
            question=question,
            method=method,
            top_k=top_k,
            filters=filters,
            deadline=started + (timeout_s or self.config.total_timeout_s),
        )
