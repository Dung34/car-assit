"""Test API v1 chạy trên service giả (USE_FAKES), không cần DB hay API key."""

import pytest
from fastapi.testclient import TestClient

from src.api import deps
from src.api.main import create_app
from src.core.config import get_settings


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("USE_FAKES", "1")
    get_settings.cache_clear()
    deps._services.cache_clear()
    yield TestClient(create_app())
    get_settings.cache_clear()
    deps._services.cache_clear()


def test_health(client):
    assert client.get("/api/v1/health").json() == {"status": "ok"}


def test_documents(client):
    docs = client.get("/api/v1/documents").json()
    assert {d["doc_id"] for d in docs} >= {"fx-vf8-2024-manual-vi"}


def test_search_returns_each_method_separately(client):
    r = client.post("/api/v1/search", json={"query": "đèn áp suất lốp màu vàng"})
    assert r.status_code == 200
    body = r.json()
    assert set(body["results"]) == {"bm25", "dense", "hybrid_rrf"}
    for method, hits in body["results"].items():
        assert hits, method
        assert [h["rank"] for h in hits] == list(range(1, len(hits) + 1))
        assert all(h["method"] == method for h in hits)


def test_chat_answer_has_citation(client):
    r = client.post("/api/v1/chat", json={"question": "đèn áp suất lốp màu vàng nghĩa là gì"})
    body = r.json()
    assert r.status_code == 200
    assert body["behavior"] == "answer" and body["citations"] and body["trace_id"]


def test_chat_abstains_without_evidence(client):
    r = client.post("/api/v1/chat", json={"question": "zzzz qqqq"})
    assert r.json()["behavior"] == "abstain"
    assert r.json()["citations"] == []


def test_ingest_markdown_then_duplicate(client):
    files = {"file": ("note.md", "# Bảo dưỡng\nThay dầu mỗi 12000 km.".encode(), "text/markdown")}
    first = client.post("/api/v1/ingest", files=files, data={"doc_type": "faq"}).json()
    assert first["status"] == "indexed" and first["num_chunks"] == 1
    files = {"file": ("note.md", "# Bảo dưỡng\nThay dầu mỗi 12000 km.".encode(), "text/markdown")}
    second = client.post("/api/v1/ingest", files=files, data={"doc_type": "faq"}).json()
    assert second["status"] == "duplicate" and second["num_chunks"] == 0


def test_ingest_unsupported_format(client):
    files = {"file": ("a.txt", b"x", "text/plain")}
    r = client.post("/api/v1/ingest", files=files, data={"doc_type": "faq"})
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "unsupported_format"


def test_validation_error_shape(client):
    r = client.post("/api/v1/chat", json={"question": ""})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(
    ("question", "expected_chunk"),
    [
        ("Xe được bảo hành trong bao lâu?", "fx-vf8-warranty-vi#a1b2c3d4#00000"),
        ("Trường hợp nào không được bảo hành?", "fx-vf8-warranty-vi#a1b2c3d4#00001"),
        ("Cách bật chế độ giữ phanh tự động?", "fx-vf8-2024-manual-vi#a1b2c3d4#00002"),
    ],
)
def test_chat_cites_the_right_chunk(client, question, expected_chunk):
    body = client.post("/api/v1/chat", json={"question": question}).json()
    assert body["behavior"] == "answer"
    assert [c["chunk_id"] for c in body["citations"]] == [expected_chunk]


@pytest.mark.parametrize("question", ["Giá VF 9 bao nhiêu", "Lịch bảo dưỡng định kỳ?"])
def test_chat_abstains_when_corpus_has_no_evidence(client, question):
    body = client.post("/api/v1/chat", json={"question": question}).json()
    assert body["behavior"] == "abstain" and body["citations"] == []


@pytest.mark.parametrize(
    "question",
    [
        "cách khởi động xe",
        "cách mở cốp xe",
        "xe tự động có cần bảo dưỡng không",
    ],
)
@pytest.mark.parametrize("method", ["bm25", "dense", "hybrid_rrf"])
def test_chat_abstains_when_question_does_not_match_available_evidence(client, question, method):
    body = client.post(
        "/api/v1/chat",
        json={"question": question, "method": method},
    ).json()
    assert body["behavior"] == "abstain" and body["citations"] == []


@pytest.mark.parametrize("method", ["bm25", "dense", "hybrid_rrf"])
def test_chat_still_finds_auto_hold_in_each_retrieval_method(client, method):
    body = client.post(
        "/api/v1/chat",
        json={"question": "cách bật chế độ giữ phanh tự động", "method": method},
    ).json()
    assert body["behavior"] == "answer"
    assert [citation["chunk_id"] for citation in body["citations"]] == [
        "fx-vf8-2024-manual-vi#a1b2c3d4#00002"
    ]


@pytest.mark.parametrize(
    ("question", "expected_chunk"),
    [
        ("Trường hợp nào không được bảo hành?", "fx-vf8-warranty-vi#a1b2c3d4#00001"),
        ("đèn áp suất lốp màu vàng", "fx-vf8-2024-manual-vi#a1b2c3d4#00000"),
    ],
)
def test_chat_dense_retrieval_preserves_other_supported_topics(client, question, expected_chunk):
    body = client.post(
        "/api/v1/chat",
        json={"question": question, "method": "dense"},
    ).json()
    assert body["behavior"] == "answer"
    assert body["citations"][0]["chunk_id"] == expected_chunk


@pytest.mark.parametrize(
    ("filters", "expected_behavior"),
    [
        ({"model": "VF 8"}, "answer"),
        ({"model": "VF 9"}, "abstain"),
        ({"model_year": 2024}, "answer"),
        ({"model_year": 2023}, "abstain"),
    ],
)
def test_chat_applies_vehicle_filters(client, filters, expected_behavior):
    body = client.post(
        "/api/v1/chat",
        json={
            "question": "Cách bật chế độ giữ phanh tự động?",
            "filters": filters,
        },
    ).json()
    assert body["behavior"] == expected_behavior
    if expected_behavior == "answer":
        assert body["citations"][0]["chunk_id"] == "fx-vf8-2024-manual-vi#a1b2c3d4#00002"
    else:
        assert body["citations"] == []


def test_search_applies_model_and_year_filters(client):
    body = client.post(
        "/api/v1/search",
        json={
            "query": "Cách bật chế độ giữ phanh tự động?",
            "filters": {"model": "VF 9", "model_year": 2024},
        },
    ).json()
    assert all(not hits for hits in body["results"].values())
