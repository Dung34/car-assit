"""Endpoint search: kết quả riêng của từng method (BM25, Dense, RRF)."""

from __future__ import annotations

import time

from fastapi import APIRouter

from src.api.deps import Svc
from src.api.schemas import SearchRequest, SearchResponse
from src.core.errors import RetrievalError

router = APIRouter()


@router.post("/search", response_model=SearchResponse)
def search(req: SearchRequest, svc: Svc) -> SearchResponse:
    results, latency = {}, {}
    for method in req.methods:
        start = time.perf_counter()
        try:
            results[method] = svc.retrievers[method].search(req.query, req.top_k, req.filters)
        except Exception as exc:
            raise RetrievalError(f"{method} thất bại: {exc}") from exc
        latency[method] = int((time.perf_counter() - start) * 1000)
    return SearchResponse(query=req.query, results=results, latency_ms=latency)
