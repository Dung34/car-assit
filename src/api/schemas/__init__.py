"""Request/response Pydantic của API v1 (tách khỏi domain). Xem docs/DATA-CONTRACT.md mục 5."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.domain.citations import Answer
from src.domain.documents import DocType, Language, RetrievalMethod, RetrievedChunk, SearchFilter


class _Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IngestMetadata(_Schema):
    """Form fields đi kèm file upload ở POST /api/v1/ingest."""

    doc_type: DocType
    title: str | None = None  # Mặc định: tên file
    model: str | None = None
    model_year: int | None = None
    language: Language = Language.VI
    effective_date: date | None = None


class IngestResponse(_Schema):
    doc_id: str
    status: Literal["indexed", "duplicate", "failed"]
    num_pages: int
    num_chunks: int
    warnings: list[str] = Field(default_factory=list)


class DocumentSummary(_Schema):
    doc_id: str
    title: str
    doc_type: DocType
    model: str | None
    model_year: int | None
    num_chunks: int


class SearchRequest(_Schema):
    query: str = Field(min_length=1, max_length=2000)
    methods: list[RetrievalMethod] = ["bm25", "dense", "hybrid_rrf"]
    top_k: int = Field(default=5, ge=1, le=50)
    filters: SearchFilter | None = None


class SearchResponse(_Schema):
    query: str
    results: dict[RetrievalMethod, list[RetrievedChunk]]  # Mỗi method một danh sách riêng
    latency_ms: dict[RetrievalMethod, int]


class ChatRequest(_Schema):
    question: str = Field(min_length=1, max_length=2000)
    method: RetrievalMethod = "hybrid_rrf"
    top_k: int = Field(default=5, ge=1, le=20)
    filters: SearchFilter | None = None


class ChatResponse(Answer):
    trace_id: str


class ErrorBody(_Schema):
    code: Literal[
        "validation_error",
        "unsupported_format",
        "not_found",
        "llm_error",
        "retrieval_error",
        "internal",
    ]
    message: str


class ErrorResponse(_Schema):
    error: ErrorBody
