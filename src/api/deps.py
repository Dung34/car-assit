"""Dependency injection: nơi duy nhất nối A (ingestion/storage) → B (retrieval) → C (generation).

`_build_real_services` dựng module thật (src/api/real.py); USE_FAKES=1 dùng service giả.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Protocol

from fastapi import Depends

from src.api.schemas import IngestMetadata, IngestResponse
from src.core.config import Settings, get_settings
from src.domain.citations import Answer
from src.domain.documents import RetrievalMethod, RetrievedChunk
from src.domain.ports import DocumentStore, Retriever


class IngestService(Protocol):
    """Owner: Ingestion (A). parse → chunk → DocumentStore.add → Indexer.index."""

    def ingest(self, filename: str, content: bytes, meta: IngestMetadata) -> IngestResponse: ...


class Generator(Protocol):
    """Owner: Generation (C). question + context → Answer có citation."""

    def generate(self, question: str, context: list[RetrievedChunk]) -> Answer: ...


@dataclass
class Services:
    store: DocumentStore
    retrievers: Mapping[RetrievalMethod, Retriever]
    generator: Generator
    ingest: IngestService


def _build_fake_services() -> Services:
    from src.api.fakes import (
        FakeDocumentStore,
        FakeGenerator,
        FakeIngestService,
        FakeRetriever,
    )

    store = FakeDocumentStore()
    return Services(
        store=store,
        retrievers={m: FakeRetriever(store, m) for m in ("bm25", "dense", "hybrid_rrf")},
        generator=FakeGenerator(store),
        ingest=FakeIngestService(store),
    )


def _build_real_services(settings: Settings) -> Services:
    from src.api.real import build_real

    store, retrievers, generator, ingest = build_real(settings)
    return Services(store=store, retrievers=retrievers, generator=generator, ingest=ingest)


@lru_cache
def _services(use_fakes: bool) -> Services:
    return _build_fake_services() if use_fakes else _build_real_services(get_settings())


def get_services() -> Services:
    return _services(get_settings().use_fakes)


Svc = Annotated[Services, Depends(get_services)]
