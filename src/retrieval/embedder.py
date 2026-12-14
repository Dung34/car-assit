"""Embedder gọi OpenRouter qua OpenAI SDK (endpoint /embeddings tương thích OpenAI)."""

from __future__ import annotations

import unicodedata

from openai import OpenAI, OpenAIError

from src.core.config import Settings
from src.core.errors import RetrievalError
from src.domain.ports import Embedder


class OpenRouterEmbedder:
    """Implement `Embedder`. Dùng chung cho indexing (ghi) và dense retrieval (đọc).

    Model, số chiều và base URL mặc định nằm ở `Settings`; tạo qua `make_embedder`.

    Retry dùng cơ chế sẵn của OpenAI SDK: 429, 5xx, timeout, lỗi kết nối được thử lại với
    exponential backoff tối đa `max_retries` lần. Lỗi còn lại sau đó → `RetrievalError`.
    """

    def __init__(
        self,
        api_key: str,
        model_name: str,
        dim: int,
        base_url: str,
        batch_size: int = 128,
        max_retries: int = 5,
        timeout: float = 60.0,
        client: OpenAI | None = None,
    ) -> None:
        self.model_name = model_name
        self.dim = dim
        self._batch_size = batch_size
        self._client = client or OpenAI(
            api_key=api_key, base_url=base_url, max_retries=max_retries, timeout=timeout
        )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), self._batch_size):
            vectors.extend(self._embed_batch(texts[i : i + self._batch_size]))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._embed_batch([text])[0]

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        batch = [unicodedata.normalize("NFC", t) for t in texts]
        try:
            # Không truyền `dimensions`: model trả đúng số chiều gốc (1536)
            resp = self._client.embeddings.create(model=self.model_name, input=batch)
        except OpenAIError as e:
            raise RetrievalError(f"embedding thất bại ({self.model_name}): {e}") from e

        data = resp.data or []
        if len(data) != len(batch):
            raise RetrievalError(f"embedding trả {len(data)} vector cho {len(batch)} input")
        # API không cam kết thứ tự: sắp lại theo `index` để vector khớp đúng text
        vectors = [d.embedding for d in sorted(data, key=lambda d: d.index)]
        for v in vectors:
            if len(v) != self.dim:
                raise RetrievalError(f"vector {len(v)} chiều, cần {self.dim} ({self.model_name})")
        return vectors


def make_embedder(
    settings: Settings,
    *,
    timeout: float = 60.0,
    max_retries: int = 5,
) -> OpenRouterEmbedder:
    """Embedder theo .env, dùng chung cho build_index (ghi) và run_retrieval (đọc)."""
    api_key = settings.openrouter_api_key
    if api_key is None or not api_key.get_secret_value():
        raise RetrievalError("cần OPENROUTER_API_KEY trong .env")
    return OpenRouterEmbedder(
        api_key=api_key.get_secret_value(),
        model_name=settings.embedding_model,
        dim=settings.embedding_dim,
        base_url=settings.embedding_base_url,
        timeout=timeout,
        max_retries=max_retries,
    )


class CachingEmbedder:
    """Implement `Embedder`: bọc embedder khác, nhớ vector của `embed_query` theo text (NFC).

    Dense và hybrid_rrf (qua dense con) cùng embed một câu hỏi; bọc lại để mỗi câu chỉ
    gọi API một lần. `embed_documents` chuyển thẳng xuống, không cache.
    """

    def __init__(self, inner: Embedder) -> None:
        self._inner = inner
        self.model_name = inner.model_name
        self.dim = inner.dim
        self._queries: dict[str, list[float]] = {}

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._inner.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        key = unicodedata.normalize("NFC", text)
        if key not in self._queries:
            self._queries[key] = self._inner.embed_query(text)
        return self._queries[key]
