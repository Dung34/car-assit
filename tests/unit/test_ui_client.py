"""Tests for request payloads sent by the Streamlit API client."""

import json

import httpx

from ui.client import ApiClient


def test_chat_sends_vehicle_filters():
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"behavior": "abstain"})

    client = ApiClient("http://test", transport=httpx.MockTransport(handle))
    client.chat("câu hỏi", "hybrid_rrf", 5, None, "VF 8", 2024)

    assert len(requests) == 1
    assert json.loads(requests[0].content) == {
        "question": "câu hỏi",
        "method": "hybrid_rrf",
        "top_k": 5,
        "filters": {"model": "VF 8", "model_year": 2024},
    }
