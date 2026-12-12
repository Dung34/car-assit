"""Endpoint upload/ingest tài liệu và liệt kê tài liệu."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile

from src.api.deps import Svc
from src.api.schemas import DocumentSummary, IngestMetadata, IngestResponse
from src.core.config import get_settings
from src.core.errors import UnsupportedFormat, ValidationFailed
from src.domain.documents import DocType, Language

router = APIRouter()


@router.post("/ingest", response_model=IngestResponse)
async def ingest(
    file: Annotated[UploadFile, File()],
    doc_type: Annotated[DocType, Form()],
    svc: Svc,
    title: Annotated[str | None, Form()] = None,
    model: Annotated[str | None, Form()] = None,
    model_year: Annotated[int | None, Form()] = None,
    language: Annotated[Language, Form()] = Language.VI,
    effective_date: Annotated[str | None, Form()] = None,
) -> IngestResponse:
    filename = file.filename or ""
    if not filename.lower().endswith((".pdf", ".md")):
        raise UnsupportedFormat("Chỉ hỗ trợ .pdf và .md")
    content = await file.read()
    if len(content) > get_settings().max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"File vượt quá {get_settings().max_upload_mb} MB")
    try:
        meta = IngestMetadata(
            doc_type=doc_type,
            title=title or None,
            model=model or None,
            model_year=model_year,
            language=language,
            effective_date=effective_date or None,
        )
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc
    return svc.ingest.ingest(filename, content, meta)


@router.get("/documents", response_model=list[DocumentSummary])
def list_documents(svc: Svc) -> list[DocumentSummary]:
    return [
        DocumentSummary(
            doc_id=d.doc_id,
            title=d.title,
            doc_type=d.doc_type,
            model=d.model,
            model_year=d.model_year,
            num_chunks=len(svc.store.list_chunks(d.doc_id)),
        )
        for d in svc.store.list_documents()
    ]
