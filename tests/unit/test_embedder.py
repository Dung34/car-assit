import unicodedata
from types import SimpleNamespace

import pytest
from openai import OpenAIError

from src.core.config import Settings
from src.core.errors import RetrievalError
from src.domain.ports import Embedder
from src.retrieval.embedder import CachingEmbedder, OpenRouterEmbedder, make_embedder
from tests.unit.fakes import FakeEmbedder


class FakeClient:
    """Giả `OpenAI` client: trả vector [len(text), i] theo thứ tự đảo ngược để test sắp lại."""

    def __init__(self, dim: int = 4, error: Exception | None = None, drop: int = 0) -> None:
        self.dim = dim
        self.error = error
        self.drop = drop
        self.calls: list[dict] = []
        self.embeddings = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        texts = kwargs["input"]
        data = [
            SimpleNamespace(index=i, embedding=[float(len(t))] + [float(i)] * (self.dim - 1))
            for i, t in enumerate(texts)
        ]
        return SimpleNamespace(data=list(reversed(data))[self.drop :])


def _embedder(client: FakeClient | None, **kwargs) -> OpenRouterEmbedder:
    """client=None dựng OpenAI client thật (không gọi mạng khi khởi tạo)."""
    kwargs = {
        "model_name": "test/model",
        "dim": client.dim if client else 4,
        "base_url": "https://example.test/v1",
        **kwargs,
    }
    return OpenRouterEmbedder(api_key="test", client=client, **kwargs)


def test_implements_embedder_protocol():
    assert isinstance(_embedder(FakeClient()), Embedder)


def test_make_embedder_uses_settings(monkeypatch):
    for name in ("EMBEDDING_MODEL", "EMBEDDING_DIM", "EMBEDDING_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None, openrouter_api_key="test")
    embedder = make_embedder(settings)
    assert str(embedder._client.base_url).rstrip("/") == settings.embedding_base_url
    assert embedder.model_name == settings.embedding_model
    assert embedder.dim == settings.embedding_dim


def test_client_retries_configurable():
    assert _embedder(None, max_retries=7)._client.max_retries == 7


def test_reorders_by_index():
    texts = ["a", "bb", "ccc"]
    vectors = _embedder(FakeClient()).embed_documents(texts)
    assert [v[0] for v in vectors] == [1.0, 2.0, 3.0]


def test_splits_into_batches():
    client = FakeClient()
    vectors = _embedder(client, batch_size=2).embed_documents(["a", "b", "c", "d", "e"])
    assert len(vectors) == 5
    assert [len(c["input"]) for c in client.calls] == [2, 2, 1]


def test_does_not_send_dimensions_param():
    client = FakeClient()
    _embedder(client).embed_query("pin cao áp")
    assert "dimensions" not in client.calls[0]
    assert client.calls[0]["model"] == "test/model"


def test_normalizes_input_to_nfc():
    client = FakeClient()
    _embedder(client).embed_query(unicodedata.normalize("NFD", "Bảo dưỡng"))
    assert unicodedata.is_normalized("NFC", client.calls[0]["input"][0])


def test_empty_list_makes_no_call():
    client = FakeClient()
    assert _embedder(client).embed_documents([]) == []
    assert client.calls == []


def test_wrong_dimension_raises():
    embedder = _embedder(FakeClient(dim=4), dim=1536)
    with pytest.raises(RetrievalError, match="4 chiều"):
        embedder.embed_query("pin")


def test_missing_vectors_raise():
    with pytest.raises(RetrievalError, match="2 vector cho 3 input"):
        _embedder(FakeClient(drop=1)).embed_documents(["a", "b", "c"])


def test_api_error_maps_to_retrieval_error():
    embedder = _embedder(FakeClient(error=OpenAIError("429 rate limited")))
    with pytest.raises(RetrievalError) as exc:
        embedder.embed_query("pin")
    assert exc.value.code == "retrieval_error"
    assert isinstance(exc.value.__cause__, OpenAIError)


def test_caching_embedder_embeds_each_query_once():
    inner = FakeEmbedder()
    embedder = CachingEmbedder(inner)
    assert isinstance(embedder, Embedder)
    assert (embedder.model_name, embedder.dim) == (inner.model_name, inner.dim)
    first = embedder.embed_query("Pin cao áp")
    # Cùng câu dạng NFD vẫn trúng cache
    assert embedder.embed_query(unicodedata.normalize("NFD", "Pin cao áp")) == first
    assert inner.calls == [["Pin cao áp"]]


def test_caching_embedder_passes_documents_through():
    inner = FakeEmbedder()
    embedder = CachingEmbedder(inner)
    embedder.embed_documents(["a", "b"])
    embedder.embed_documents(["a", "b"])
    assert inner.calls == [["a", "b"], ["a", "b"]]
