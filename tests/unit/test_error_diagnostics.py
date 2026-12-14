"""Failed stages and partial traces remain useful without storing provider input/credentials."""

import json

import httpx
import pytest
from openai import APIConnectionError, APITimeoutError, BadRequestError, RateLimitError

from src.agent.loop import run_agent
from src.api import agent_service
from src.api.agent_service import AgentChatService
from src.api.schemas import AgentChatRequest
from src.core.config import AgentConfig, Settings
from src.core.diagnostics import describe_error, trace_operation
from src.core.errors import LLMError, RetrievalError
from src.domain.ports import ChatTurn, ToolCall
from src.domain.tools import ToolContext
from tests.unit import tool_fixtures

SECRET = "fixture-provider-secret-do-not-store"


def provider_error(message="Request path cannot be relayed", status=400):
    request = httpx.Request(
        "POST",
        f"https://example.test/chat?key={SECRET}",
        headers={"Authorization": f"Bearer {SECRET}"},
    )
    response = httpx.Response(status, request=request)
    error_class = RateLimitError if status == 429 else BadRequestError
    cause = error_class(
        f"{message}; prompt={SECRET}",
        response=response,
        body={"message": message, "prompt": SECRET, "key": SECRET},
    )
    try:
        raise LLMError("provider failed") from cause
    except LLMError as error:
        return error


def test_exact_known_provider_error_without_arbitrary_body():
    details = describe_error(provider_error(), "llm_chat")
    assert details["code"] == "request_path_not_relayed"
    assert details["provider_message"] == "Request path cannot be relayed"
    assert details["http_status"] == 400
    assert details["cause_type"] == "BadRequestError"
    assert SECRET not in json.dumps(details)
    assert "Authorization" not in json.dumps(details)


def test_unknown_provider_text_is_not_copied():
    details = describe_error(provider_error(f"unknown failure {SECRET}"), "llm_chat")
    assert details["code"] == "invalid_request"
    assert details["provider_message"] is None
    assert SECRET not in json.dumps(details)


@pytest.mark.parametrize(
    "status,code,retryable",
    [
        (401, "authentication", False),
        (403, "permission_denied", False),
        (429, "rate_limit", True),
        (503, "provider_unavailable", True),
    ],
)
def test_http_diagnosis(status, code, retryable):
    details = describe_error(provider_error("unknown", status), "llm_chat")
    assert (details["http_status"], details["code"], details["retryable"]) == (
        status,
        code,
        retryable,
    )


@pytest.mark.parametrize(
    "error_class,code", [(APITimeoutError, "timeout"), (APIConnectionError, "connection_error")]
)
def test_network_diagnosis(error_class, code):
    error = error_class(request=httpx.Request("POST", "https://example.test/"))
    details = describe_error(error, "llm_chat")
    assert details["code"] == code and details["retryable"]


def test_observer_preserves_exception_and_prior_steps():
    trace = [{"type": "policy", "branch": "normal"}]
    original = provider_error()
    with pytest.raises(LLMError) as caught:
        with trace_operation(trace, "llm", "llm_chat", call_number=1):
            raise original
    assert caught.value is original
    assert trace[0]["type"] == "policy"
    assert trace[1]["status"] == "error"
    assert trace[1]["call_number"] == 1
    assert trace[1]["error_details"]["http_status"] == 400
    assert trace[1]["latency_ms"] >= 0


class Retriever:
    def search(self, *args, **kwargs):
        return []


class LLM:
    model = "test/model"

    def __init__(self, retrieval_failure=False):
        self.calls = 0
        self.retrieval_failure = retrieval_failure

    def chat(self, *args, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return ChatTurn(
                text=None,
                model=self.model,
                input_tokens=12,
                output_tokens=3,
                tool_calls=[ToolCall(id="s", name="search_docs", arguments='{"query":"sạc VF 5"}')],
            )
        raise provider_error()


def run(llm, sink, retriever=None):
    return run_agent(
        "Hướng dẫn sạc VF 5",
        llm=llm,
        registry=tool_fixtures.registry(retriever or Retriever(), documents={"d": {"doc_id": "d"}}),
        tool_ctx=ToolContext(trace_id="t", session_id="s", request_id="r"),
        documents={},
        template="{user_vehicles}\n# @footer\n\n# @final_note\nHết lượt.\n# @figure_images\nẢnh.",
        prompt_version="test",
        config=AgentConfig(),
        vehicle_names={},
        trace_sink=sink,
    )


def test_real_loop_keeps_successful_tool_before_second_llm_failure():
    trace = []
    with pytest.raises(LLMError):
        run(LLM(), trace)
    assert [s["type"] for s in trace] == ["policy", "llm", "tool", "llm"]
    assert trace[2]["status"] == "no_data"  # The fixture returns an empty search result.
    assert trace[-1]["call_number"] == 2
    assert trace[-1]["error_details"]["http_status"] == 400


def test_real_loop_records_retrieval_failure_as_tool_not_llm():
    class BrokenRetriever:
        def search(self, *args, **kwargs):
            raise RetrievalError("backend failed")

    trace = []
    # Retrieval errors are handled as ToolError so the agent can continue; the
    # scripted second LLM call then fails independently. Preserve both events.
    with pytest.raises(LLMError):
        run(LLM(), trace, BrokenRetriever())
    failed_tool = next(s for s in trace if s["type"] == "tool" and s["status"] == "error")
    assert failed_tool["name"] == "search_docs"
    assert failed_tool["stage"] == "retrieval"
    assert failed_tool["code"] == "internal"
    assert "backend failed" not in json.dumps(trace)
    assert trace[-1]["type"] == "llm" and trace[-1]["status"] == "error"


class Live(dict):
    documents = {}

    def at(self, snapshot_id):
        return self

    def active(self):
        return self


def service(monkeypatch, llm, saved):
    settings = Settings(
        _env_file=None, llm_provider="openrouter", llm_model="test/model", llm_api_key=SECRET
    )
    svc = AgentChatService(
        settings,
        Live(hybrid_rrf=Retriever()),
        lambda r: r,
        lambda ids: [],
        lambda tid, payload: saved.append(payload),
    )
    svc._llm = llm
    return svc


def test_service_saves_partial_steps_and_observed_usage(monkeypatch):
    saved = []
    svc = service(monkeypatch, LLM(), saved)
    with pytest.raises(LLMError):
        svc.answer(AgentChatRequest(question="Hướng dẫn sạc VF 5"))
    payload = saved[0]
    assert payload["status"] == "error" and payload["error"] == "LLMError"
    assert payload["llm_calls"] == 2
    assert (payload["input_tokens"], payload["output_tokens"]) == (12, 3)
    assert payload["usage_complete"] is False
    assert payload["error_details"]["step_index"] == 3
    assert payload["error_details"]["provider"] == "openrouter"
    assert payload["error_details"]["model"] == "test/model"
    assert payload["error_details"]["frames"]
    assert SECRET not in json.dumps(payload)


def test_setup_failure_is_also_saved(monkeypatch):
    saved = []
    svc = service(monkeypatch, None, saved)

    def broken(settings):
        raise LLMError("cần LLM_API_KEY trong .env")

    monkeypatch.setattr(agent_service, "make_llm", broken)
    with pytest.raises(LLMError):
        svc.answer(AgentChatRequest(question="q"))
    assert saved[0]["error_details"]["stage"] == "llm_setup"
    assert saved[0]["error_details"]["code"] == "llm_configuration"
    assert saved[0]["llm_calls"] is None
