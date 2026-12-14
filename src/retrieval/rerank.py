"""Xếp lại ứng viên retrieval trước khi trả lời (cấu hình `retrieval.rerank`).

Reranker chuyên dụng qua OpenRouter `POST /rerank` (mặc định mongodb/rerank-3). Lỗi 429/5xx được
thử lại; reranker vẫn lỗi thì `RerankingRetriever` trả thứ tự gốc kèm cảnh báo, không làm hỏng
câu trả lời.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

from src.core.config import OPENROUTER_BASE_URL, RerankConfig, RetrievalConfig, Settings
from src.core.errors import RetrievalError
from src.domain.documents import Chunk, RetrievedChunk, SearchFilter
from src.domain.ports import Reranker, Retriever

logger = logging.getLogger(__name__)

_RETRY_STATUS = {429, 500, 502, 503, 504, 524, 529}
# Rerank nằm trên đường trả lời (/chat): giới hạn tổng thời gian chờ trước khi dùng thứ tự gốc,
# tối đa khoảng (max_retries + 1) × timeout + các lần chờ (≤ _MAX_WAIT_S mỗi lần)
_TIMEOUT_S = 10.0
_MAX_WAIT_S = 5.0


def _where(chunk: Chunk) -> str:
    return " > ".join(chunk.section_path) or f"trang {chunk.page_start}"


class _Client:
    """POST JSON tới OpenRouter, thử lại 429/5xx và lỗi kết nối. Lỗi cuối → RetrievalError."""

    def __init__(
        self,
        api_key: str,
        *,
        max_retries: int = 2,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = client or httpx.Client(timeout=_TIMEOUT_S)
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._max_retries = max_retries
        self._sleep = sleep
        self.cost = 0.0  # USD theo usage.cost, cộng dồn

    def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{OPENROUTER_BASE_URL}{path}"
        for attempt in range(self._max_retries + 1):
            last = attempt == self._max_retries
            try:
                resp = self._http.post(url, json=payload, headers=self._headers)
            except httpx.HTTPError as e:
                if last:
                    raise RetrievalError(f"rerank lỗi kết nối: {type(e).__name__}") from None
                self._sleep(0.5 * 2**attempt)
                continue
            if resp.status_code in _RETRY_STATUS and not last:
                retry_after = resp.headers.get("retry-after", "")
                wait = float(retry_after) if retry_after.isdigit() else 0.5 * 2**attempt
                self._sleep(min(wait, _MAX_WAIT_S))
                continue
            if resp.status_code != 200:
                raise RetrievalError(f"rerank lỗi HTTP {resp.status_code}: {resp.text[:200]}")
            try:
                body = resp.json()
            except ValueError:
                raise RetrievalError(
                    f"rerank trả body không phải JSON: {resp.text[:200]}"
                ) from None
            if not isinstance(body, dict):
                raise RetrievalError("rerank trả body không phải object JSON")
            self.cost += (body.get("usage") or {}).get("cost") or 0.0
            return body
        raise AssertionError("unreachable")


class OpenRouterReranker:
    """Reranker chuyên dụng qua `POST /rerank`; điểm là `relevance_score`."""

    def __init__(self, client: _Client, model: str) -> None:
        self._client = client
        self.model = model

    def score(self, query: str, chunks: list[Chunk]) -> list[float]:
        documents = [f"{_where(c)}\n{c.text}" for c in chunks]
        body = self._client.post(
            "/rerank", {"model": self.model, "query": query, "documents": documents}
        )
        try:
            scores = {int(r["index"]): float(r["relevance_score"]) for r in body["results"]}
        except (KeyError, TypeError, ValueError):
            raise RetrievalError(f"rerank trả body thiếu results: {str(body)[:200]}") from None
        if set(scores) != set(range(len(chunks))):
            raise RetrievalError(f"rerank trả {len(scores)}/{len(chunks)} điểm")
        return [scores[i] for i in range(len(chunks))]


def no_rerank(retriever: Retriever) -> Retriever:
    """Hàm bọc khi tắt rerank: trả nguyên retriever."""
    return retriever


def answer_retriever(
    settings: Settings, config: RetrievalConfig
) -> Callable[[Retriever], Retriever]:
    """Hàm bọc retriever cho đường trả lời theo `retrieval.rerank`; tắt thì trả nguyên retriever.

    Dựng reranker một lần (kiểm tra API key ngay), dùng chung cho mọi lần bọc.
    """
    if config.rerank is None:
        return no_rerank
    rerank = config.rerank
    reranker = make_reranker(settings, rerank)
    return lambda retriever: RerankingRetriever(retriever, reranker, rerank.candidates)


def make_reranker(settings: Settings, config: RerankConfig) -> Reranker:
    key = settings.openrouter_api_key
    if key is None or not key.get_secret_value():
        raise RetrievalError(
            "rerank cần OPENROUTER_API_KEY trong .env (hoặc retrieval.rerank: null)"
        )
    return OpenRouterReranker(_Client(key.get_secret_value()), config.model)


class RerankingRetriever:
    """Implement `Retriever`: lấy `candidates` ứng viên từ `base`, xếp lại bằng `reranker`."""

    def __init__(self, base: Retriever, reranker: Reranker, candidates: int) -> None:
        self.base = base
        self.reranker = reranker
        self.candidates = candidates
        self.method = base.method

    def search(
        self, query: str, top_k: int = 5, filters: SearchFilter | None = None
    ) -> list[RetrievedChunk]:
        hits = self.base.search(query, top_k=max(self.candidates, top_k), filters=filters)
        if len(hits) <= 1:
            return hits[:top_k]
        try:
            scores = self.reranker.score(query, [h.chunk for h in hits])
        except RetrievalError as e:
            logger.warning("rerank lỗi, dùng thứ tự %s gốc: %s", self.method, e)
            return hits[:top_k]
        order = sorted(range(len(hits)), key=lambda i: (-scores[i], i))[:top_k]
        return [
            RetrievedChunk(chunk=hits[i].chunk, rank=rank, score=scores[i], method=hits[i].method)
            for rank, i in enumerate(order, 1)
        ]
