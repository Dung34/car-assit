"""Endpoint chat có citation."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from src.api.deps import Svc
from src.api.schemas import ChatRequest, ChatResponse
from src.core.errors import LLMError, RetrievalError

router = APIRouter()


@router.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, svc: Svc) -> ChatResponse:
    try:
        context = svc.retrievers[req.method].search(req.question, req.top_k, req.filters)
    except Exception as exc:
        raise RetrievalError(f"Truy xuất thất bại: {exc}") from exc
    try:
        answer = svc.generator.generate(req.question, context)
    except Exception as exc:
        raise LLMError(f"Sinh câu trả lời thất bại: {exc}") from exc
    return ChatResponse(**answer.model_dump(), trace_id=str(uuid.uuid4()))
