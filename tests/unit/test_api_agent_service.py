"""AgentChatService: chuyển AgentResult sang response và chặn đường dẫn ảnh ra ngoài processed."""

from types import SimpleNamespace

import pytest

from src.agent.figures import FigureCitation
from src.agent.loop import AgentResult, AgentStep
from src.api.agent_service import AgentChatService, NotFound, to_response
from src.api.schemas import AgentChatRequest
from src.domain.citations import Answer


def _figure(path):
    return SimpleNamespace(doc_id="d", figure_id="d#p001-01", image_path=path)


def test_to_response_maps_figures_and_hides_trace():
    result = AgentResult(
        answer=Answer(
            question="q",
            answer="a [1]",
            behavior="answer",
            llm_model="m",
            prompt_version="agent.v7",
            latency_ms=1,
        ),
        figures=[
            FigureCitation(
                label="p001-01",
                figure_id="d#p001-01",
                doc_id="d",
                pdf_page=1,
                section_id=None,
                image_path="figures/x.png",
                callout="1",
                callout_text="nút",
            )
        ],
        steps=[AgentStep(tool="search_docs", arguments={"query": "q"}, markers=[1])],
        stop_reason="final",
        llm_calls=2,
        figures_offered={"p001-01": "d#p001-01"},
        figures_requested=[{"figure": "p001-01", "callout": "1"}],
        trace=[{"type": "llm"}],
    )
    req = AgentChatRequest(question="q")
    out = to_response(req, result, debug=False)
    assert out.trace == []
    assert out.figures[0].image_url == "/api/v1/figures/image?doc_id=d&figure_id=d%23p001-01"
    assert "image_path" not in out.figures[0].model_dump()
    assert out.figures_offered[0].model_dump() == {
        "label": "p001-01",
        "figure_id": "d#p001-01",
        "doc_id": "d",
        "image_url": "/api/v1/figures/image?doc_id=d&figure_id=d%23p001-01",
    }
    assert out.figures_requested == [{"figure": "p001-01", "callout": "1"}]
    assert to_response(req, result, debug=True).trace == [{"type": "llm"}]


class _Live(dict):
    documents = {"d": {}}

    def at(self, snapshot_id):
        return self

    def active(self):
        return self


@pytest.mark.parametrize("path", ["../../etc/passwd", "missing.png"])
def test_figure_image_rejects_bad_paths(tmp_path, path):
    settings = SimpleNamespace(data_dir=tmp_path)
    live = _Live()
    svc = AgentChatService(
        settings, live, lambda r: r, lambda ids: [_figure(path)], lambda *a: None
    )
    with pytest.raises(NotFound):
        svc.figure_image("d", "d#p001-01")


def test_figure_image_ok(tmp_path):
    (tmp_path / "processed").mkdir()
    (tmp_path / "processed" / "x.png").write_bytes(b"png")
    settings = SimpleNamespace(data_dir=tmp_path)
    live = _Live()
    svc = AgentChatService(
        settings, live, lambda r: r, lambda ids: [_figure("x.png")], lambda *a: None
    )
    content, media_type = svc.figure_image("d", "d#p001-01")
    assert content.read_bytes() == b"png" and media_type == "image/png"


def test_answer_masks_pii_in_question(monkeypatch):
    from src.api import agent_service
    from src.core.config import get_settings

    seen = {}

    def fake_run_agent(question, **kwargs):
        seen["question"] = question
        raise RuntimeError("stop")  # Chỉ cần dữ liệu đưa vào agent

    monkeypatch.setattr(agent_service, "run_agent", fake_run_agent)
    traces = []
    svc = AgentChatService(
        get_settings(),
        _Live(hybrid_rrf=None),
        lambda r: r,
        lambda ids: [],
        lambda tid, payload: traces.append(payload),
    )
    svc._llm = object()
    req = AgentChatRequest(question="Xe VF 6 của tôi, gọi 0901234567")
    with pytest.raises(RuntimeError):
        svc.answer(req)
    assert seen["question"] == "Xe VF 6 của tôi, gọi <PHONE>"
    # Request lỗi vẫn có trace
    assert [t["status"] for t in traces] == ["error"]
    assert traces[0]["error"] == "RuntimeError"


def _result(behavior="answer"):
    return AgentResult(
        answer=Answer(
            question="q",
            answer="a [1]",
            behavior=behavior,
            llm_model="m",
            prompt_version="agent.v9",
            latency_ms=1,
        ),
        steps=[],
        stop_reason="final",
        llm_calls=1,
        tool_outputs=[{"tool": "estimate_installment", "result": {"loan_vnd": 1}}],
        warnings=["w"],
    )


def test_to_response_returns_trace_id_and_tool_outputs_only_for_answer():
    req = AgentChatRequest(question="q")
    out = to_response(req, _result(), debug=False, trace_id="t-1")
    assert out.trace_id == "t-1"
    assert out.tool_outputs[0]["tool"] == "estimate_installment"
    assert out.warnings == ["w"]
    assert to_response(req, _result("clarify"), debug=False, trace_id="t-1").tool_outputs == []


@pytest.mark.parametrize("traffic_type", ["user", "eval"])
def test_answer_saves_trace_under_returned_trace_id(monkeypatch, traffic_type):
    from src.api import agent_service
    from src.core.config import get_settings

    monkeypatch.setattr(agent_service, "run_agent", lambda question, **kw: _result())
    traces = {}
    svc = AgentChatService(
        get_settings(),
        _Live(hybrid_rrf=None),
        lambda r: r,
        lambda ids: [],
        lambda tid, payload: traces.update({tid: payload}),
    )
    svc._llm = object()
    out = svc.answer(AgentChatRequest(question="q", traffic_type=traffic_type))
    assert list(traces) == [out.trace_id]
    assert out.tool_outputs and traces[out.trace_id]["status"] != "error"
    assert traces[out.trace_id]["traffic_type"] == traffic_type
