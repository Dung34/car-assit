"""Dependency injection: nơi duy nhất nối ingestion/storage → retrieval → agent và tool.

`_build_real_services` dựng module thật (src/api/real.py).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from src.core.config import Settings, get_settings
from src.domain.documents import RetrievalMethod
from src.domain.ports import Retriever


@dataclass
class Services:
    retrievers: Mapping[RetrievalMethod, Retriever]  # /search: method gốc, không rerank
    agent: object  # POST /agent/chat (src/api/agent_service.py)


def _build_real_services(settings: Settings) -> Services:
    from src.api.real import build_real

    retrievers, agent = build_real(settings)
    return Services(retrievers=retrievers, agent=agent)


@lru_cache
def get_services() -> Services:
    return _build_real_services(get_settings())


Svc = Annotated[Services, Depends(get_services)]
