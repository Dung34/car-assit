import json

import httpx
import pytest

from src.core.config import RerankConfig, RetrievalConfig, Settings
from src.core.errors import RetrievalError
from src.domain.ports import Reranker
from src.retrieval.rerank import (
    OpenRouterReranker,
    RerankingRetriever,
    _Client,
    answer_retriever,
)
from tests.unit.fakes import load_retrieved


def _client(handler, sleeps=None, max_retries=3):
    return _Client(
        "sk-test",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=(sleeps.append if sleeps is not None else lambda s: None),
        max_retries=max_retries,
    )


def _chunks():
    return [r.chunk for r in load_retrieved()]


def test_openrouter_scores_in_input_order_and_tracks_cost():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        n = len(seen["body"]["documents"])
        results = [{"index": i, "relevance_score": i / 10} for i in reversed(range(n))]
        return httpx.Response(200, json={"results": results, "usage": {"cost": 0.002}})

    client = _client(handler)
    reranker = OpenRouterReranker(client, "mongodb/rerank-3")
    assert isinstance(reranker, Reranker)
    chunks = _chunks()
    assert reranker.score("áp suất lốp", chunks) == [i / 10 for i in range(len(chunks))]
    assert seen["url"] == "https://openrouter.ai/api/v1/rerank"
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"]["model"] == "mongodb/rerank-3"
    # Mỗi document có đường dẫn mục để reranker hiểu ngữ cảnh của bảng ngắn
    assert seen["body"]["documents"][0].startswith("An toàn > Giám sát áp suất lốp\n")
    assert client.cost == pytest.approx(0.002)


def test_retries_429_with_retry_after_then_succeeds():
    calls, sleeps = [], []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "2"})
        if len(calls) == 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 0.9}]})

    reranker = OpenRouterReranker(_client(handler, sleeps), "m")
    assert reranker.score("q", _chunks()[:1]) == [0.9]
    assert sleeps == [2.0, 1.0]


def test_gives_up_after_retries_and_does_not_retry_client_errors():
    statuses = []

    def handler(request):
        statuses.append(1)
        return httpx.Response(500, text="boom")

    with pytest.raises(RetrievalError, match="HTTP 500"):
        OpenRouterReranker(_client(handler, max_retries=2), "m").score("q", _chunks())
    assert len(statuses) == 3

    statuses.clear()
    with pytest.raises(RetrievalError, match="HTTP 401"):
        OpenRouterReranker(
            _client(lambda r: statuses.append(1) or httpx.Response(401, text="expired")), "m"
        ).score("q", _chunks())
    assert len(statuses) == 1


def test_connection_error_message_has_no_credentials():
    def handler(request):
        raise httpx.ConnectError("sk-test leaked?")

    with pytest.raises(RetrievalError) as exc:
        OpenRouterReranker(_client(handler, max_retries=1), "m").score("q", _chunks())
    assert "sk-test" not in str(exc.value)
    assert "ConnectError" in str(exc.value)


def test_missing_scores_raise():
    handler = lambda r: httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 1}]})  # noqa: E731
    with pytest.raises(RetrievalError, match="1/3"):
        OpenRouterReranker(_client(handler), "m").score("q", _chunks())


class FakeBase:
    method = "hybrid_rrf"

    def __init__(self):
        self.calls = []

    def search(self, query, top_k=5, filters=None):
        self.calls.append(top_k)
        return load_retrieved()[:top_k]


class FakeReranker:
    model = "fake"

    def __init__(self, scores=None, error=None):
        self.scores, self.error = scores, error

    def score(self, query, chunks):
        if self.error:
            raise self.error
        return self.scores[: len(chunks)]


def test_reranking_retriever_reorders_candidates():
    base = FakeBase()
    retriever = RerankingRetriever(base, FakeReranker([0.1, 0.9, 0.5]), candidates=20)
    hits = retriever.search("q", top_k=2)
    assert base.calls == [20]
    original = load_retrieved()
    assert [h.chunk.chunk_id for h in hits] == [
        original[1].chunk.chunk_id,
        original[2].chunk.chunk_id,
    ]
    assert [(h.rank, h.score, h.method) for h in hits] == [
        (1, 0.9, "hybrid_rrf"),
        (2, 0.5, "hybrid_rrf"),
    ]
    assert retriever.method == "hybrid_rrf"


def test_reranking_retriever_falls_back_on_error(caplog):
    retriever = RerankingRetriever(FakeBase(), FakeReranker(error=RetrievalError("429")), 20)
    hits = retriever.search("q", top_k=2)
    assert hits == load_retrieved()[:2]
    assert "rerank lỗi" in caplog.text


def test_answer_retriever_respects_config():
    settings = Settings(_env_file=None, openrouter_api_key="sk-test")
    base = FakeBase()
    assert answer_retriever(settings, RetrievalConfig(rerank=None))(base) is base
    wrapped = answer_retriever(settings, RetrievalConfig(rerank=RerankConfig(candidates=7)))(base)
    assert isinstance(wrapped, RerankingRetriever)
    assert (wrapped.candidates, wrapped.reranker.model) == (7, "mongodb/rerank-3")
    with pytest.raises(RetrievalError, match="OPENROUTER_API_KEY"):
        answer_retriever(Settings(_env_file=None), RetrievalConfig(rerank=RerankConfig()))


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"error": {"message": "upstream"}}),
        httpx.Response(200, text="<html>bad gateway</html>"),
        httpx.Response(200, json=[1, 2]),
    ],
)
def test_bad_body_raises_retrieval_error_so_retriever_falls_back(response, caplog):
    reranker = OpenRouterReranker(_client(lambda r: response), "m")
    with pytest.raises(RetrievalError):
        reranker.score("q", _chunks())
    hits = RerankingRetriever(FakeBase(), reranker, 20).search("q", top_k=2)
    assert hits == load_retrieved()[:2]


def test_retry_after_is_capped():
    calls, sleeps = [], []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "3600"})
        return httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 1}]})

    OpenRouterReranker(_client(handler, sleeps), "m").score("q", _chunks()[:1])
    assert sleeps == [5.0]
