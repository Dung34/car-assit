"""Service thật cho API: nối Ingestion (A) → Retrieval (B) → Generation (C) bằng module có sẵn."""

from __future__ import annotations

import hashlib
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path

import yaml

from src.api.schemas import IngestMetadata, IngestResponse
from src.core.config import Settings, load_generation_config
from src.core.errors import AppError, UnsupportedFormat, ValidationFailed
from src.domain.citations import Answer
from src.domain.documents import Document, RetrievalMethod, RetrievedChunk, SourceFormat
from src.domain.ports import LLMClient, Retriever
from src.generation.answer import answer_question
from src.generation.llm.openai_compat import make_llm
from src.generation.prompts import load_prompt
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.errors import IngestionError, UnsupportedFormatError
from src.ingestion.export import export_snapshot
from src.ingestion.pipeline import IngestionPipeline
from src.retrieval.factory import Retrievers, load_retrievers
from src.retrieval.runfile import Snapshot, load_snapshot
from src.storage.db import make_engine, make_session_factory
from src.storage.repositories.documents import PostgresDocumentStore


class LiveRetrievers:
    """Giữ retriever của snapshot hiện tại; dựng lại sau mỗi lần ingest để thấy tài liệu mới."""

    def __init__(
        self, settings: Settings, store: PostgresDocumentStore, chunker: FixedSizeChunker
    ) -> None:
        self._settings = settings
        self._store = store
        self._chunker = chunker
        self._lock = threading.RLock()
        self._current: Retrievers | None = None
        self.documents: dict[str, dict] = {}
        self._loaded = False

    def reload(self) -> None:
        with self._lock:
            documents, chunks = self._store.read_snapshot(
                chunk_config_hash=self._chunker.config_hash()
            )
            old, self._current = self._current, None
            if old is not None:
                old.close()
            if not documents:
                self.documents = {}
                self._loaded = True
                return
            out_dir = self._settings.data_dir / "processed"
            export_snapshot(documents, chunks, self._chunker, out_dir)
            snapshot: Snapshot = load_snapshot(out_dir)
            self._current = load_retrievers(self._settings, snapshot=snapshot)
            self.documents = snapshot.documents
            self._loaded = True

    def __getitem__(self, method: RetrievalMethod) -> Retriever:
        with self._lock:
            if not self._loaded:
                self.reload()
            if self._current is None:
                return _EmptyRetriever(method)
            return self._current[method]


class _EmptyRetriever:
    def __init__(self, method: RetrievalMethod) -> None:
        self.method = method

    def search(self, query, top_k=5, filters=None) -> list[RetrievedChunk]:
        return []


class RealGenerator:
    def __init__(self, settings: Settings, live: LiveRetrievers) -> None:
        self._settings = settings
        self._live = live
        self._llm: LLMClient | None = None

    def generate(self, question: str, context: list[RetrievedChunk]) -> Answer:
        if self._llm is None:
            self._llm = make_llm(self._settings)
        config = load_generation_config(self._settings.config_path)
        prompt_version, template = load_prompt(config.prompt)
        return answer_question(
            question,
            context,
            llm=self._llm,
            template=template,
            prompt_version=prompt_version,
            documents=self._live.documents,
            max_context_chunks=config.max_context_chunks,
        )


class RealIngestService:
    def __init__(self, pipeline: IngestionPipeline, live: LiveRetrievers) -> None:
        self._pipeline = pipeline
        self._live = live

    def ingest(self, filename: str, content: bytes, meta: IngestMetadata) -> IngestResponse:
        suffix = Path(filename).suffix.lower()
        if suffix not in (".pdf", ".md"):
            raise UnsupportedFormat("Chỉ hỗ trợ .pdf và .md")
        if not content:
            raise ValidationFailed("File rỗng")
        sha = hashlib.sha256(content).hexdigest()
        document = Document(
            doc_id=f"upload-{sha[:12]}",
            title=meta.title or Path(filename).stem,
            source_uri=f"upload://{filename}",
            format=SourceFormat.PDF if suffix == ".pdf" else SourceFormat.MARKDOWN,
            doc_type=meta.doc_type,
            model=meta.model,
            model_year=meta.model_year,
            language=meta.language,
            effective_date=meta.effective_date,
            checksum_sha256=sha,
            retrieved_at=datetime.now(UTC),
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{document.doc_id}{suffix}"
            path.write_bytes(content)
            try:
                result = self._pipeline.ingest(path, document)
            except UnsupportedFormatError as exc:
                raise UnsupportedFormat(str(exc)) from exc
            except IngestionError as exc:
                raise ValidationFailed(str(exc)) from exc
        if result.status != "duplicate":
            self._live.reload()
        return IngestResponse(
            doc_id=result.document.doc_id,
            status="duplicate" if result.status == "duplicate" else "indexed",
            num_pages=result.num_pages,
            num_chunks=0 if result.status == "duplicate" else len(result.chunks),
            warnings=result.warnings,
        )


def _chunker(settings: Settings) -> FixedSizeChunker:
    config = yaml.safe_load(settings.config_path.read_text(encoding="utf-8")) or {}
    ingestion = config.get("ingestion") or {}
    return FixedSizeChunker(
        chunk_size=ingestion.get("chunk_size", 800),
        chunk_overlap=ingestion.get("chunk_overlap", 100),
    )


def build_real(settings: Settings):
    """Trả (store, retrievers, generator, ingest) thật; cần DATABASE_URL và LLM_*/embedding key."""
    if not settings.database_url:
        raise AppError("Thiếu DATABASE_URL trong .env (hoặc chạy với USE_FAKES=1)")
    store = PostgresDocumentStore(make_session_factory(make_engine(settings.database_url)))
    chunker = _chunker(settings)
    live = LiveRetrievers(settings, store, chunker)
    return (
        store,
        live,
        RealGenerator(settings, live),
        RealIngestService(IngestionPipeline(store, chunker), live),
    )
