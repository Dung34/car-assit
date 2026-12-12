"""Gọi OpenRouter thật (tốn phí, cần mạng). Tự skip khi không có OPENROUTER_API_KEY.

Điền OPENROUTER_API_KEY vào .env (hoặc export), rồi chạy từ thư mục gốc repo:
    pytest tests/integration -v
"""

import pytest

from src.core.config import Settings
from src.domain.documents import SearchFilter
from src.indexing.vector import VectorIndexer
from src.indexing.vector_store import InMemoryVectorStore
from src.retrieval.dense import DenseRetriever
from src.retrieval.embedder import OpenRouterEmbedder, make_embedder
from tests.unit.fakes import load_chunks

SETTINGS = Settings()
# Copy .env.example mà chưa điền key thì giá trị là chuỗi rỗng, không phải None
API_KEY = SETTINGS.openrouter_api_key.get_secret_value() if SETTINGS.openrouter_api_key else ""
pytestmark = pytest.mark.skipif(not API_KEY, reason="cần OPENROUTER_API_KEY trong .env")

TIRE_PRESSURE_EN = {"fx-vf6-2025-manual-en#a1b2c3d4#00001", "fx-vf6-2025-manual-en#a1b2c3d4#00005"}


@pytest.fixture(scope="module")
def embedder() -> OpenRouterEmbedder:
    return make_embedder(SETTINGS)


def test_returns_configured_dimensions(embedder):
    vectors = embedder.embed_documents(["Đèn cảnh báo áp suất lốp", "tire pressure warning"])
    assert len(vectors) == 2
    assert all(len(v) == SETTINGS.embedding_dim for v in vectors)


def test_vietnamese_query_finds_english_chunk(embedder):
    # BM25 không làm được việc này (xem test_query_does_not_cross_languages)
    chunks = load_chunks()
    store = InMemoryVectorStore()
    VectorIndexer(embedder, store).index(chunks)
    english_docs = sorted({c.doc_id for c in chunks if c.language == "en"})

    results = DenseRetriever(embedder, store).search(
        "áp suất lốp khuyến nghị", top_k=2, filters=SearchFilter(doc_ids=english_docs)
    )
    assert {r.chunk.chunk_id for r in results} & TIRE_PRESSURE_EN
