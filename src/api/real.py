"""Service thật cho API: nối Retrieval → Tool → Agent bằng module có sẵn."""

from __future__ import annotations

from src.api.agent_service import AgentChatService
from src.core.config import Settings, load_retrieval_config
from src.core.errors import AppError
from src.retrieval.live import LiveRetrievers
from src.retrieval.rerank import answer_retriever
from src.storage.db import make_engine, make_session_factory
from src.storage.repositories.documents import PostgresDocumentStore
from src.storage.repositories.snapshots import SnapshotStore
from src.tools.runtime import ToolRuntime


def build_real(settings: Settings):
    """Trả (retrievers, agent chat) thật.

    Cần DATABASE_URL, LLM_*/embedding key và OPENROUTER_API_KEY khi bật retrieval.rerank.
    """
    if not settings.database_url:
        raise AppError("Thiếu DATABASE_URL trong .env")
    sessions = make_session_factory(make_engine(settings.database_url))
    store = PostgresDocumentStore(sessions)
    live = LiveRetrievers(settings, SnapshotStore(sessions))
    rerank = answer_retriever(settings, load_retrieval_config(settings.config_path))
    runtime = ToolRuntime(settings, sessions, live=live, rerank=rerank)
    return (
        live,
        AgentChatService(
            settings,
            live,
            rerank,
            store.list_figures,
            runtime.traces.record_trace,
            tools=runtime,
        ),
    )
