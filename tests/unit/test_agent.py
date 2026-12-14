import json
from pathlib import Path

import pytest

from src.agent.answer import FINAL_ANSWER_TOOL
from src.agent.loop import NO_FINAL_ANSWER, run_agent
from src.agent.messages import search_docs_tool
from src.core.config import AgentConfig, load_agent_config
from src.domain.documents import RetrievedChunk, SearchFilter
from src.domain.figures import NO_VLM, Callout, Figure, FigureDescription
from src.domain.ports import ChatTurn, ToolCall
from src.domain.tools import ToolContext
from src.generation.prompts import load_prompt
from tests.unit import tool_fixtures
from tests.unit.fakes import load_documents, load_retrieved

APP_DIR = Path(__file__).parents[2]


class ScriptedLLM:
    """Trả lần lượt các ChatTurn cho trước; ghi lại messages và tool_choice mỗi lượt."""

    model = "fake/agent"

    def __init__(self, *turns: ChatTurn) -> None:
        self.turns = list(turns)
        self.calls: list[dict] = []

    def chat(self, messages, *, tools, tool_choice="auto", max_tokens=1024, timeout=None):
        self.calls.append(
            {
                "messages": [dict(m) for m in messages],
                "tool_choice": tool_choice,
                "tools": tools,
                "max_tokens": max_tokens,
            }
        )
        return self.turns.pop(0)


class FakeRetriever:
    method = "hybrid_rrf"

    def __init__(self, hits: list[RetrievedChunk]) -> None:
        self.hits = hits
        self.calls: list[tuple[str, int, SearchFilter | None]] = []

    def search(self, query, top_k=5, filters=None):
        self.calls.append((query, top_k, _requested(filters)))
        return self.hits[:top_k]


def _requested(filters):
    """Phạm vi agent chọn: bỏ ngày và doc_ids mà search_docs tự tính từ `model`."""
    if filters is None:
        return None
    doc_ids = None if filters.model else filters.doc_ids
    return filters.model_copy(update={"as_of": None, "doc_ids": doc_ids})


def _registry(retriever, documents=None):
    """Registry thật: search_docs của agent chạy qua đây (một đường tìm duy nhất)."""
    return tool_fixtures.registry(retriever, documents=documents or load_documents())


def _ctx(**values):
    return ToolContext(trace_id="t", session_id="s", request_id="r", **values)


class TableRegistry:
    """Registry giả cho tool bảng (`table`); search_docs chạy qua registry thật."""

    def __init__(self, retriever, documents=None):
        self.search = _registry(retriever, documents)

    def call(self, name, arguments, ctx):
        if name == "search_docs":
            return self.search.call(name, arguments, ctx)
        return self.table(name, arguments, ctx)


def _tool_searches(retriever, question=None):
    """Các lần tìm do LLM gọi, bỏ lần tìm bằng câu hỏi gốc (chạy song song)."""
    return [c for c in retriever.calls if c[0] != (question or QUESTION)]


def _search(*calls: dict) -> ChatTurn:
    return ChatTurn(
        text=None,
        tool_calls=[
            ToolCall(id=f"c{i}", name="search_docs", arguments=json.dumps(a, ensure_ascii=False))
            for i, a in enumerate(calls)
        ],
        model="fake/served",
        input_tokens=10,
        output_tokens=2,
    )


def _final_json(behavior: str, answer: str) -> ChatTurn:
    args = json.dumps({"behavior": behavior, "answer": answer}, ensure_ascii=False)
    return ChatTurn(
        text=None,
        tool_calls=[ToolCall(id="f", name="final_answer", arguments=args)],
        model="fake/served",
        input_tokens=5,
        output_tokens=3,
    )


FORCE = {"type": "function", "function": {"name": "final_answer"}}


def _final(text: str) -> ChatTurn:
    return ChatTurn(text=text, tool_calls=[], model="fake/served", input_tokens=5, output_tokens=3)


# Mục bắt buộc của AgentPrompt cho các test dùng template riêng
PROMPT_SECTIONS = "\n# @footer\n\n# @final_note\nHết lượt.\n# @figure_images\nẢnh.\n"
NAMES = {"VF 8": ["VF 8", "VF8"], "VF 9": ["VF 9", "VF9"]}
QUESTION = "Đèn áp suất lốp màu vàng trên vf8 là gì?"


def _run(llm, retriever=None, config=None, question=QUESTION, documents=None):
    version, template = load_prompt(APP_DIR / "configs" / "prompts" / "agent.v13.md")
    documents = documents or load_documents()
    return run_agent(
        question,
        llm=llm,
        registry=_registry(retriever or FakeRetriever(load_retrieved()), documents),
        tool_ctx=_ctx(),
        documents=documents,
        template=template,
        prompt_version=version,
        config=config or AgentConfig(top_k=2),
        vehicle_names=NAMES,
    )


def test_search_then_answer_with_citations_across_steps():
    retriever = FakeRetriever(load_retrieved())
    llm = ScriptedLLM(
        _search({"query": "đèn cảnh báo áp suất lốp", "model": "VF8"}),
        _final("Áp suất lốp thấp [1][2]."),
    )
    result = _run(llm, retriever)
    assert result.stop_reason == "final"
    assert result.answer.behavior == "answer"
    assert [c.marker for c in result.answer.citations] == [1, 2]
    assert result.answer.usage.input_tokens == 15
    # Tên xe được chuẩn hóa về đúng tên trong danh mục trước khi lọc
    assert _tool_searches(retriever) == [
        ("đèn cảnh báo áp suất lốp", 2, SearchFilter(model="VF 8"))
    ]
    tool_message = llm.calls[1]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert tool_message["content"].startswith('<tool_result name="search_docs" trust="data">')
    assert "[1] (fx-vf8-2024-manual-vi, trang 42" in tool_message["content"]


def test_tool_call_extra_content_is_sent_back_to_the_provider():
    signed = ToolCall(
        id="c0",
        name="search_docs",
        arguments=json.dumps({"query": "đèn áp suất lốp", "model": "VF 8"}),
        extra_content={"google": {"thought_signature": "sig"}},
    )
    first = ChatTurn(text=None, tool_calls=[signed], model="m", input_tokens=1, output_tokens=1)
    llm = ScriptedLLM(first, _final_json("answer", "Đèn báo áp suất lốp [1]."))
    _run(llm)
    [assistant] = [m for m in llm.calls[1]["messages"] if m.get("tool_calls")]
    assert assistant["tool_calls"][0]["extra_content"] == {"google": {"thought_signature": "sig"}}


def test_markers_stay_stable_when_chunk_returned_again():
    llm = ScriptedLLM(_search({"query": "a"}), _search({"query": "b"}), _final("Trả lời [2]."))
    result = _run(llm)
    assert len(result.answer.context) == 2
    assert [s.markers for s in result.steps] == [[1, 2], [1, 2]]


def test_user_vehicle_overrides_model_chosen_by_llm():
    retriever = FakeRetriever(load_retrieved())
    llm = ScriptedLLM(_search({"query": "lốp", "model": "VF 9"}), _final("Trả lời [1]."))
    result = _run(llm, retriever)
    assert _tool_searches(retriever)[0][2] == SearchFilter(model="VF 8")
    assert result.steps[0].arguments["model"] == "VF 8"
    assert "Mẫu xe người dùng đã nêu: VF 8." in llm.calls[0]["messages"][0]["content"]


def test_no_user_vehicle_searches_shared_docs_only():
    documents = {**load_documents(), "chung": {"doc_id": "chung", "model": None}}
    retriever = FakeRetriever(load_retrieved())
    llm = ScriptedLLM(_search({"query": "cứu hộ"}), _final("CLARIFY: Anh dùng mẫu xe nào?"))
    result = _run(llm, retriever, question="Đèn lốp màu vàng là gì?", documents=documents)
    assert _tool_searches(retriever, "Đèn lốp màu vàng là gì?")[0][2] == SearchFilter(
        doc_ids=["chung"]
    )
    assert "Mẫu xe người dùng đã nêu: chưa nêu." in llm.calls[0]["messages"][0]["content"]
    assert result.answer.behavior == "clarify"


def test_no_user_vehicle_rejects_model_guessed_by_llm():
    retriever = FakeRetriever(load_retrieved())
    llm = ScriptedLLM(_search({"query": "lốp", "model": "VF 8"}), _final("CLARIFY: mẫu nào?"))
    result = _run(llm, retriever, question="Đèn lốp màu vàng là gì?")
    assert retriever.calls == []
    assert result.steps[0].error.startswith("người dùng chưa nêu mẫu xe")


def test_several_user_vehicles_require_one_of_them():
    retriever = FakeRetriever(load_retrieved())
    llm = ScriptedLLM(
        _search(
            {"query": "lốp"}, {"query": "lốp", "model": "VF 9"}, {"query": "lốp", "model": "vf8"}
        ),
        _final("Trả lời [1]."),
    )
    result = _run(llm, retriever, question="So sánh lốp VF 8 và VF 9")
    assert result.steps[0].error.startswith("`model` phải là một trong")
    assert result.steps[1].error == "chưa có tài liệu cho mẫu VF 9"
    assert _tool_searches(retriever) == [("lốp", 2, SearchFilter(model="VF 8"))]


def test_invalid_input_is_reported_back_not_raised():
    llm = ScriptedLLM(_search({"q": "sai tên trường"}), _final("ABSTAIN: không đủ."))
    result = _run(llm)
    assert result.steps[0].error.startswith("input không hợp lệ")


def test_same_call_blocked_after_limit():
    retriever = FakeRetriever(load_retrieved())
    same = {"query": "lốp"}
    llm = ScriptedLLM(_search(same), _search(same), _search(same), _final("Trả lời [1]."))
    result = _run(llm, retriever, AgentConfig(top_k=2, max_same_call=2))
    assert len(_tool_searches(retriever)) == 2
    assert result.steps[2].error.startswith("đã tìm đúng truy vấn này")


def test_last_step_forces_final_without_tools():
    llm = ScriptedLLM(_search({"query": "a"}), _search({"query": "b"}), _final("Trả lời [1]."))
    result = _run(llm, config=AgentConfig(top_k=2, max_steps=3))
    assert [c["tool_choice"] for c in llm.calls] == ["auto", "auto", FORCE]
    assert llm.calls[2]["messages"][-1]["content"].startswith("Đã hết lượt tìm kiếm")
    assert result.stop_reason == "max_steps"
    assert result.answer.behavior == "answer"


def test_tool_budget_forces_final():
    llm = ScriptedLLM(_search({"query": "a"}, {"query": "b"}), _final("Trả lời [1]."))
    result = _run(llm, config=AgentConfig(top_k=2, max_tool_calls=2))
    assert llm.calls[1]["tool_choice"] == FORCE
    assert result.stop_reason == "max_steps"


def test_clarify_without_search():
    llm = ScriptedLLM(_final("CLARIFY: Anh/chị đang dùng mẫu xe nào?"))
    result = _run(llm)
    assert result.answer.behavior == "clarify"
    assert result.steps == []


def test_final_answer_json_written_as_text_is_accepted():
    # LLM viết JSON của final_answer vào text (trace W03): không được thành abstain chung chung
    body = '{"behavior": "clarify", "answer": "Bạn chọn màu cơ bản hay nâng cao?"}'
    for text in (body, f"```json\n{body}\n```"):
        result = _run(ScriptedLLM(_final(text)))
        assert result.answer.behavior == "clarify"
        assert result.answer.answer == "Bạn chọn màu cơ bản hay nâng cao?"


def test_answer_without_citation_is_kept():
    llm = ScriptedLLM(_search({"query": "a"}), _final("Áp suất là 240 kPa."))
    result = _run(llm)
    assert (result.answer.behavior, result.answer.answer) == ("answer", "Áp suất là 240 kPa.")


def test_tool_schema_and_base_config():
    params = search_docs_tool(["manual", "warranty_policy"])["function"]["parameters"]
    assert params["required"] == ["query"]
    assert params["additionalProperties"] is False
    assert params["$defs"]["DocType"]["enum"] == ["manual", "warranty_policy"]
    assert "warranty_policy: sổ bảo hành" in params["properties"]["doc_types"]["description"]
    final = FINAL_ANSWER_TOOL["function"]["parameters"]
    assert final["required"] == ["behavior", "answer"]
    assert final["properties"]["behavior"]["enum"] == ["answer", "clarify", "abstain"]
    config = load_agent_config(APP_DIR / "configs" / "base.yaml")
    assert config.prompt == APP_DIR / "configs" / "prompts" / "agent.v13.md"
    assert config.prompt.is_file()


def test_final_answer_json_sets_behavior_and_citations():
    llm = ScriptedLLM(_search({"query": "lốp"}), _final_json("answer", "Áp suất thấp [2]."))
    result = _run(llm)
    assert result.output_format == "json"
    assert (result.answer.behavior, result.answer.answer) == ("answer", "Áp suất thấp [2].")
    assert [c.marker for c in result.answer.citations] == [2]
    assert [t["function"]["name"] for t in llm.calls[0]["tools"]] == ["search_docs", "final_answer"]


def test_final_answer_clarify_and_abstain_keep_behavior():
    for behavior in ("clarify", "abstain"):
        result = _run(ScriptedLLM(_final_json(behavior, "Anh/chị dùng mẫu xe nào?")))
        assert result.answer.behavior == behavior
        assert result.answer.answer == "Anh/chị dùng mẫu xe nào?"
        assert result.steps == []
    llm = ScriptedLLM(_search({"query": "lốp"}), _final_json("abstain", "Chỉ thấy nhãn [1]."))
    result = _run(llm)
    assert (result.answer.behavior, [c.marker for c in result.answer.citations]) == ("abstain", [1])


def test_invalid_final_answer_is_reported_then_retried():
    bad = ChatTurn(
        text=None,
        tool_calls=[ToolCall(id="f", name="final_answer", arguments='{"behavior": "maybe"}')],
        model="fake/served",
    )
    llm = ScriptedLLM(_search({"query": "lốp"}), bad, _final_json("answer", "Đúng [1]."))
    result = _run(llm)
    error = llm.calls[2]["messages"][-1]
    assert error["role"] == "tool" and error["content"].startswith("Lỗi: final_answer không hợp lệ")
    assert result.answer.behavior == "answer"


def test_unknown_doc_type_rejected_with_available_types():
    retriever = FakeRetriever(load_retrieved())
    llm = ScriptedLLM(
        _search({"query": "lốp", "doc_types": ["spec_sheet"]}), _final_json("abstain", "Không có.")
    )
    result = _run(llm, retriever)
    assert _tool_searches(retriever) == []
    assert result.steps[0].error.startswith("không có loại tài liệu ['spec_sheet']")


def test_plain_text_final_still_parsed():
    result = _run(ScriptedLLM(_search({"query": "a"}), _final("ABSTAIN: không đủ.")))
    assert (result.output_format, result.answer.behavior) == ("text", "abstain")


def test_invalid_final_on_last_step_reports_no_final():
    bad = ChatTurn(
        text=None,
        tool_calls=[ToolCall(id="f", name="final_answer", arguments='{"answer": "cắt giữa')],
        model="fake/served",
    )
    llm = ScriptedLLM(_search({"query": "a"}), bad)
    result = _run(llm, config=AgentConfig(top_k=2, max_steps=2))
    assert result.stop_reason == "no_final"
    assert (result.answer.behavior, result.answer.answer) == ("abstain", NO_FINAL_ANSWER)
    assert len(result.answer.context) == 2  # Bằng chứng đã tìm vẫn giữ để phân tích


def test_provider_ignoring_forced_final_reports_no_final():
    llm = ScriptedLLM(_search({"query": "a"}), _search({"query": "b"}))
    result = _run(llm, config=AgentConfig(top_k=2, max_steps=2))
    assert result.stop_reason == "no_final"


def test_vehicle_with_docs_matched_loosely():
    documents = {k: {**v, "model": "VF8"} for k, v in load_documents().items()}
    retriever = FakeRetriever(load_retrieved())
    llm = ScriptedLLM(_search({"query": "lốp"}), _final_json("answer", "Đúng [1]."))
    result = _run(llm, retriever, documents=documents)
    assert _tool_searches(retriever)[0][2] == SearchFilter(model="VF 8")
    assert result.steps[0].error is None


OTHER_CHUNK = "fx-vf8-2024-manual-vi#00000000#99999"  # Chunk không có trong kết quả tìm


def _figure(page=42, order=1, callouts=(("1", "Đèn áp suất lốp"), ("2", "Còi")), chunk_id=None):
    """Mặc định hình là của chunk đầu tiên trong kết quả tìm (chunk chú thích của nó)."""
    return Figure(
        figure_id=f"fx-vf8-2024-manual-vi#fig-{page:03d}-{order:02d}",
        doc_id="fx-vf8-2024-manual-vi",
        pdf_page=page,
        bbox=[0, 0, 100, 100],
        image_path=f"figures/fx-vf8-2024-manual-vi/fig-{page:03d}-{order:02d}.png",
        image_sha256="0" * 64,
        callouts=[Callout(label=k, text=v) for k, v in callouts],
        description=FigureDescription(description_vi=""),
        vlm_model=NO_VLM,
        prompt_version=NO_VLM,
        chunk_id=chunk_id or load_retrieved()[0].chunk.chunk_id,
    )


def _final_with_figures(answer, refs):
    args = json.dumps({"behavior": "answer", "answer": answer, "figures": refs}, ensure_ascii=False)
    return ChatTurn(
        text=None,
        tool_calls=[ToolCall(id="f", name="final_answer", arguments=args)],
        model="fake/served",
    )


def _run_with_figures(llm, figures, read_image=None):
    version, template = load_prompt(APP_DIR / "configs" / "prompts" / "agent.v13.md")
    return run_agent(
        QUESTION,
        llm=llm,
        registry=_registry(FakeRetriever(load_retrieved())),
        tool_ctx=_ctx(),
        documents=load_documents(),
        template=template,
        prompt_version=version,
        config=AgentConfig(top_k=2),
        vehicle_names=NAMES,
        figures=figures,
        read_image=read_image,
    )


def test_images_of_offered_figures_follow_tool_result(tmp_path):
    for fig in ("fig-042-01", "fig-099-01"):
        path = tmp_path / "figures" / "fx-vf8-2024-manual-vi" / f"{fig}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"png-" + fig.encode())
    llm = ScriptedLLM(
        _search({"query": "đèn lốp"}),
        _search({"query": "còi"}),
        _final_with_figures("Đèn [1].", []),
    )

    def read_image(image_path):
        path = tmp_path / image_path
        return (path.read_bytes(), "image/png") if path.is_file() else None

    _run_with_figures(llm, [_figure(), _figure(page=99, chunk_id=OTHER_CHUNK)], read_image)
    images = llm.calls[1]["messages"][-1]
    assert images["role"] == "user"
    parts = images["content"]
    assert parts[1] == {"type": "text", "text": "Hình p042-01:"}
    assert parts[2]["image_url"]["url"] == "data:image/png;base64,cG5nLWZpZy0wNDItMDE="
    assert len(parts) == 3  # Chunk của p099-01 không có trong kết quả
    # Lần tìm thứ hai ra lại chunk đó: hình đã gửi ảnh thì không gửi lại
    assert llm.calls[2]["messages"][-1]["role"] == "tool"


def test_figures_of_result_chunks_are_offered_and_valid_ref_is_cited():
    llm = ScriptedLLM(
        _search({"query": "đèn lốp"}),
        _final_with_figures(
            "Đèn báo áp suất lốp thấp [1].", [{"figure": "p042-01", "callout": "1"}]
        ),
    )
    same_page = _figure(order=2).model_copy(update={"chunk_id": None})  # Không có chunk
    result = _run_with_figures(llm, [_figure(), _figure(page=99, chunk_id=OTHER_CHUNK), same_page])
    tool_message = llm.calls[1]["messages"][-1]["content"]
    assert "<figures" in tool_message
    assert "- p042-01 (hình của [1]): số 1 = Đèn áp suất lốp; số 2 = Còi" in tool_message
    assert "p099-01" not in tool_message  # Chunk của hình không có trong kết quả
    assert "- p042-02 (cùng trang với [1]): số 1 = Đèn áp suất lốp; số 2 = Còi" in tool_message
    (cited,) = result.figures
    assert (cited.label, cited.callout, cited.callout_text, cited.pdf_page) == (
        "p042-01",
        "1",
        "Đèn áp suất lốp",
        42,
    )
    assert result.answer.answer.endswith("Xem số 1 trên hình p042-01.")


def test_same_page_figures_fill_up_to_image_cap():
    llm = ScriptedLLM(_search({"query": "đèn lốp"}), _final_json("answer", "Đúng [1]."))
    neighbors = [
        _figure(order=k, callouts=()).model_copy(update={"chunk_id": None}) for k in range(2, 7)
    ]
    _run_with_figures(llm, [_figure(), *neighbors])
    tool_message = llm.calls[1]["messages"][-1]["content"]
    assert "- p042-02 (cùng trang với [1]): không có chú giải" in tool_message
    assert "p042-04" in tool_message
    assert "p042-05" not in tool_message  # Đủ MAX_IMAGES_PER_TURN ảnh mới


def test_whole_figure_is_cited_only_after_its_image_was_sent(tmp_path):
    for name in ("fig-042-01", "fig-042-03"):
        path = tmp_path / "figures" / "fx-vf8-2024-manual-vi" / f"{name}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"png")
    refs = [
        {"figure": "p042-01"},
        {"figure": "p042-01", "callout": ""},
        {"figure": "p042-03", "callout": "5"},  # Hình không có chú giải: thành cả hình
        {"figure": "p042-02"},
    ]
    neighbor = _figure(order=2).model_copy(update={"chunk_id": None})
    no_legend = _figure(order=3, callouts=()).model_copy(update={"chunk_id": None})

    def read_image(image_path):
        p = tmp_path / image_path
        return (p.read_bytes(), "image/png") if p.is_file() else None

    llm = ScriptedLLM(_search({"query": "đèn lốp"}), _final_with_figures("Đèn [1].", refs))
    result = _run_with_figures(llm, [_figure(), neighbor, no_legend], read_image)
    # Trùng bị bỏ; p042-02 không có ảnh nên LLM chưa thấy
    assert [(f.label, f.callout) for f in result.figures] == [("p042-01", None), ("p042-03", None)]
    assert result.answer.answer.endswith("Xem hình p042-01; hình p042-03.")


def test_invalid_figure_refs_are_dropped():
    llm = ScriptedLLM(
        _search({"query": "đèn lốp"}),
        _final_with_figures(
            "Đèn báo [1].",
            [{"figure": "p042-01", "callout": "9"}, {"figure": "p777-01", "callout": "1"}],
        ),
    )
    result = _run_with_figures(llm, [_figure()])
    assert result.figures == []
    assert "Xem số" not in result.answer.answer
    # Vẫn biết agent đã thấy hình nào và đã chọn gì trước khi code kiểm tra
    assert list(result.figures_offered) == ["p042-01"]
    assert result.figures_requested == [
        {"figure": "p042-01", "callout": "9"},
        {"figure": "p777-01", "callout": "1"},
    ]


def test_icon_codes_from_results_are_kept_and_cited():
    hits = load_retrieved()
    first = hits[0].chunk.model_copy(
        update={"text": hits[0].chunk.text + " Biểu tượng TPMS [biểu tượng:item1_2] sẽ hiện."}
    )
    hits[0] = hits[0].model_copy(update={"chunk": first})
    llm = ScriptedLLM(
        _search({"query": "đèn lốp"}),
        _final_json("answer", "Biểu tượng TPMS [biểu tượng:item1_2] sáng [1]. [biểu tượng:bịa]"),
    )
    result = _run(llm, FakeRetriever(hits))
    assert result.answer.answer == "Biểu tượng TPMS [biểu tượng:item1_2] sáng [1]. "
    (icon,) = result.icons  # Mã không có trong kết quả tìm bị bỏ
    assert (icon.icon_id, icon.doc_id) == ("item1_2", first.doc_id)
    assert icon.image_path == f"figures/{first.doc_id}/icons/item1_2.png"


def test_no_figures_means_plain_tool_result():
    llm = ScriptedLLM(_search({"query": "đèn lốp"}), _final_json("answer", "Đúng [1]."))
    result = _run(llm)
    assert "<figures" not in llm.calls[1]["messages"][-1]["content"]
    assert result.figures == []


class QueryRetriever(FakeRetriever):
    """Trả kết quả khác nhau theo query: câu hỏi gốc ra `question_hits`."""

    def __init__(self, hits, question_hits):
        super().__init__(hits)
        self.question_hits = question_hits

    def search(self, query, top_k=5, filters=None):
        self.calls.append((query, top_k, filters))
        return (self.question_hits if query == QUESTION else self.hits)[:top_k]


def test_question_search_is_merged_into_first_search_and_traced():
    hits = load_retrieved()
    retriever = QueryRetriever(hits[:1], [hits[0], hits[1]])
    llm = ScriptedLLM(
        _search({"query": "đèn lốp"}),
        _search({"query": "còi"}),
        _final_json("answer", "Đèn [1] [2]."),
    )
    result = _run(llm, retriever)
    assert sorted(c[0] for c in retriever.calls) == sorted([QUESTION, "đèn lốp", "còi"])
    first, second = result.steps
    assert (first.markers, first.question_markers) == ([1, 2], [2])
    assert (second.markers, second.question_markers) == ([1], [])  # Chỉ gộp vào lần đầu
    assert "[2]" in llm.calls[1]["messages"][-1]["content"]
    assert [e["type"] for e in result.trace] == [
        "policy",
        "llm",
        "tool",
        "search",
        "llm",
        "tool",
        "llm",
        "post_check",
    ]
    question = result.trace[3]
    assert (question["source"], question["query"], question["added"]) == ("question", QUESTION, [2])
    assert [r["marker"] for r in question["results"]] == [1, 2]
    assert result.trace[-1]["citations"] == [1, 2]
    assert [e["i"] for e in result.trace] == list(range(8))


def test_several_searches_in_one_turn_keep_order():
    retriever = FakeRetriever(load_retrieved())
    llm = ScriptedLLM(_search({"query": "a"}, {"query": "b"}), _final_json("answer", "Đ [1]."))
    result = _run(llm, retriever)
    assert sorted(c[0] for c in _tool_searches(retriever)) == ["a", "b"]
    assert [s.arguments["query"] for s in result.steps] == ["a", "b"]
    tool_messages = [m for m in llm.calls[1]["messages"] if m["role"] == "tool"]
    assert len(tool_messages) == 2


def test_step_caption_figures_are_offered_as_whole_figure():
    step = _figure(callouts=(("1", "Độ cao"),)).model_copy(
        update={"callout_issues": ["step_caption"]}
    )
    llm = ScriptedLLM(_search({"query": "đèn lốp"}), _final_json("answer", "Đèn [1]."))
    _run_with_figures(llm, [step])
    assert (
        "- p042-01 (hình của [1]): hình minh họa bước 1: Độ cao; không có số trên hình"
        in llm.calls[1]["messages"][-1]["content"]
    )


def test_html_figures_are_offered_by_chunk():
    from src.agent.figures import FigureCatalog, FigureRef

    hit = load_retrieved()[0]
    chunk = hit.chunk.model_copy(
        update={"page_start": None, "page_end": None, "section_id": "om-5"}
    )
    html_hit = hit.model_copy(update={"chunk": chunk})
    figure = Figure(
        figure_id=f"{chunk.doc_id}#om-5-01",
        doc_id=chunk.doc_id,
        section_id="om-5",
        image_path="figures/x/om-5-01.png",
        image_sha256="0" * 64,
        callouts=[Callout(label="1", text="Cổng sạc")],
        description=FigureDescription(description_vi=""),
        vlm_model=NO_VLM,
        prompt_version=NO_VLM,
        chunk_id=chunk.chunk_id,
    )
    catalog = FigureCatalog([figure])
    assert "- om-5-01 (hình của [3]): số 1 = Cổng sạc" in catalog.offer([(3, html_hit)])
    (cited,) = catalog.resolve([FigureRef(figure="om-5-01", callout="1")])
    assert (cited.section_id, cited.pdf_page, cited.callout_text) == ("om-5", None, "Cổng sạc")


def test_policy_outside_abstains_without_llm_call():
    llm = ScriptedLLM()
    result = _run(llm, question="Xe Toyota Vios giá bao nhiêu?")
    assert llm.calls == []
    assert (result.stop_reason, result.answer.behavior) == ("policy", "abstain")
    assert result.trace == [{"type": "policy", "branch": "outside", "i": 0}]


def test_policy_safety_adds_note_to_system_prompt():
    llm = ScriptedLLM(_final_json("abstain", "Liên hệ cứu hộ."))
    result = _run(llm, question="Xe VF 8 bị mất phanh")
    assert "Ưu tiên an toàn" in llm.calls[0]["messages"][0]["content"]
    assert result.trace[0] == {"type": "policy", "branch": "safety", "i": 0}


def test_token_budget_forces_final_answer():
    big = _search({"query": "đèn lốp"}).model_copy(update={"input_tokens": 90})
    llm = ScriptedLLM(big, _final_json("abstain", "Chưa đủ."))
    result = _run(llm, config=AgentConfig(top_k=2, max_total_tokens=100))
    assert llm.calls[1]["tool_choice"] == FORCE
    assert result.stop_reason == "budget"


def test_total_timeout_stops_loop(monkeypatch):
    from src.agent import loop

    now = [0.0]
    monkeypatch.setattr(loop.time, "perf_counter", lambda: now[0])

    class SlowLLM(ScriptedLLM):
        def chat(self, messages, **kwargs):
            now[0] = 100.0  # Lượt LLM đầu trả về sau deadline
            return super().chat(messages, **kwargs)

    llm = SlowLLM(_search({"query": "đèn lốp"}))
    result = _run(llm, config=AgentConfig(top_k=2, total_timeout_s=10))
    assert len(llm.calls) == 1
    assert (result.stop_reason, result.answer.answer) == ("timeout", loop.TIMEOUT_ANSWER)


def test_llm_timeout_past_deadline_becomes_timeout(monkeypatch):
    from src.agent import loop
    from src.core.errors import LLMError

    now = [0.0]
    monkeypatch.setattr(loop.time, "perf_counter", lambda: now[0])

    class SlowLLM(ScriptedLLM):
        def chat(self, messages, **kwargs):
            now[0] = 100.0
            raise LLMError("timeout")

    result = _run(SlowLLM(), config=AgentConfig(top_k=2, total_timeout_s=10))
    assert result.stop_reason == "timeout"


def test_on_event_reports_progress_without_arguments():
    events = []
    llm = ScriptedLLM(_search({"query": "đèn lốp 0901234567"}), _final_json("answer", "Lốp [1]."))
    version, template = load_prompt(APP_DIR / "configs" / "prompts" / "agent.v13.md")
    run_agent(
        QUESTION,
        llm=llm,
        registry=_registry(FakeRetriever(load_retrieved())),
        tool_ctx=_ctx(),
        documents=load_documents(),
        template=template,
        prompt_version=version,
        config=AgentConfig(top_k=2),
        vehicle_names=NAMES,
        on_event=events.append,
    )
    assert [e["status"] for e in events] == ["llm", "tool", "tool_done", "llm"]
    assert events[1]["label"] == "Đang tìm trong tài liệu"
    assert "0901234567" not in json.dumps(events, ensure_ascii=False)


def test_every_llm_turn_uses_configured_max_output_tokens():
    # Mặc định 1024 của client làm final_answer dài bị cắt (JSON hỏng → no_final)
    llm = ScriptedLLM(_search({"query": "lốp"}), _final_json("answer", "Lốp [1]."))
    _run(llm, config=AgentConfig(top_k=2, max_output_tokens=3000))
    assert [c["max_tokens"] for c in llm.calls] == [3000, 3000]
    base = load_agent_config(APP_DIR / "configs" / "base.yaml")
    assert base.max_output_tokens == 2048


def test_system_prompt_gets_today_from_tool_context():
    from datetime import date

    from src.domain.tools import ToolContext

    llm = ScriptedLLM(_final("ABSTAIN: không đủ."))
    ctx = ToolContext(trace_id="t", session_id="s", request_id="r", as_of=date(2026, 11, 18))
    run_agent(
        QUESTION,
        llm=llm,
        registry=_registry(FakeRetriever(load_retrieved())),
        documents=load_documents(),
        template="Hôm nay là {today}." + PROMPT_SECTIONS,
        prompt_version="t",
        config=AgentConfig(top_k=2),
        vehicle_names=NAMES,
        tool_ctx=ctx,
    )
    assert llm.calls[0]["messages"][0]["content"].startswith("Hôm nay là 18/11/2026.")


def test_guardrail_draft_tool_remains_outside_chat_allowlist():
    proposed = ChatTurn(
        text=None,
        tool_calls=[ToolCall(id="draft", name="draft_request", arguments="{}")],
        model="fake/served",
        input_tokens=1,
        output_tokens=1,
    )
    llm = ScriptedLLM(proposed, _final_json("clarify", "Bạn muốn biết thông tin nào?"))

    result = _run(llm)

    assert result.steps[0].tool == "draft_request"
    assert result.steps[0].error == "không có tool draft_request"
    assert all(schema["function"]["name"] != "draft_request" for schema in llm.calls[0]["tools"])


def test_structured_tool_result_reaches_model_with_amounts_and_public_hotline():
    from datetime import date

    from src.domain.tools import ToolContext, ToolResult

    payload = {"fee_vnd": 18000000, "total_vnd": 1900000000, "hotline": "1900 2323"}

    class Registry(TableRegistry):
        def schemas(self):
            return [{"function": {"name": "estimate_on_road_cost"}}]

        def table(self, name, arguments, ctx):
            return ToolResult(status="ok", result=payload)

    llm = ScriptedLLM(
        ChatTurn(
            text=None,
            tool_calls=[ToolCall(id="cost", name="estimate_on_road_cost", arguments="{}")],
            model="fake/served",
            input_tokens=1,
            output_tokens=1,
        ),
        _final_json("clarify", "Bạn muốn xem thêm khoản nào?"),
    )
    run_agent(
        "Chi phí lăn bánh VF 8?",
        llm=llm,
        registry=Registry(FakeRetriever(load_retrieved())),
        documents=load_documents(),
        template="Test" + PROMPT_SECTIONS,
        prompt_version="test",
        config=AgentConfig(),
        vehicle_names=NAMES,
        offer_tables=True,
        tool_ctx=ToolContext(
            trace_id="t", session_id="s", request_id="r", as_of=date(2026, 11, 18)
        ),
    )

    content = llm.calls[1]["messages"][-1]["content"]
    assert json.loads(content.splitlines()[1])["result"] == payload


@pytest.mark.parametrize("retry", [False, True], ids=["first-call", "retry"])
@pytest.mark.parametrize(
    ("status", "details", "missing_fields", "expected", "mixed"),
    [
        ("need_info", {}, ["province"], "Bạn đăng ký xe ở tỉnh hoặc thành phố nào?", False),
        ("need_info", {}, ["vehicle.version"], "Bạn muốn tính cho phiên bản xe nào?", False),
        (
            "ok",
            {"complete": False, "total_known_vnd": 118000000, "not_included": ["plate_fee"]},
            [],
            "Tổng tạm tính: 118.000.000 đồng",
            False,
        ),
        (
            "ok",
            {"complete": True, "total_known_vnd": 118000000, "not_included": []},
            [],
            "Chi phí lăn bánh đầy đủ là 118.000.000 đồng",
            False,
        ),
        (
            "ok",
            {"complete": False, "total_known_vnd": 118000000, "not_included": ["plate_fee"]},
            [],
            "Tổng tạm tính: 118.000.000 đồng",
            True,
        ),
        (
            "ok",
            {"complete": True, "total_known_vnd": 118000000, "not_included": []},
            [],
            "Chi phí lăn bánh đầy đủ là 118.000.000 đồng",
            True,
        ),
    ],
)
def test_on_road_estimate_respects_tool_completeness(
    status, details, missing_fields, expected, mixed, retry
):
    from src.domain.tools import ToolResult, ToolSource
    from tests.unit.tool_fixtures import context

    sources = (
        [
            ToolSource(
                kind="table",
                ref="price:fixture",
                title="Giá mẫu",
                doc_id="fx-price",
                source_uri="https://example.org/price",
                locator="row-1",
                quote="Giá niêm yết mẫu",
            )
        ]
        if status == "ok"
        else []
    )

    class Registry(TableRegistry):
        def schemas(self):
            return [{"function": {"name": "estimate_on_road_cost"}}]

        def table(self, name, arguments, ctx):
            if retry and not arguments.get("province"):
                return ToolResult(status="need_info", missing_fields=["province"])
            return ToolResult(
                status=status, result=details, missing_fields=missing_fields, sources=sources
            )

    args = '{"province":"Hà Nội"}' if retry else "{}"
    calls = [ToolCall(id="cost", name="estimate_on_road_cost", arguments=args)]
    answer = "Chi phí lăn bánh đầy đủ là 118.000.000 đồng [1]."
    question = "VF 8 lăn bánh hết bao nhiêu?"
    if mixed:
        calls.append(
            ToolCall(id="manual", name="search_docs", arguments='{"query":"bảo hành pin"}')
        )
        answer += (
            "\n\n**Bảo hành pin**\nPin được bảo hành dài hạn. Áp dụng cho chủ xe đầu tiên [2]."
        )
        question = "VF 8 Plus lăn bánh ở Hà Nội hết bao nhiêu, và bảo hành pin bao lâu?"

    prior_turns = []
    if retry:
        prior_turns.append(
            ChatTurn(
                text=None,
                tool_calls=[ToolCall(id="first", name="estimate_on_road_cost", arguments="{}")],
                model="fake/served",
                input_tokens=1,
                output_tokens=1,
            )
        )
    llm = ScriptedLLM(
        *prior_turns,
        ChatTurn(
            text=None,
            tool_calls=calls,
            model="fake/served",
            input_tokens=1,
            output_tokens=1,
        ),
        _final_json("answer", answer),
    )
    result = run_agent(
        question,
        llm=llm,
        registry=Registry(FakeRetriever(load_retrieved()[:1] if mixed else [])),
        documents=load_documents(),
        template="Test" + PROMPT_SECTIONS,
        prompt_version="test",
        config=AgentConfig(),
        vehicle_names=NAMES,
        offer_tables=True,
        tool_ctx=context(),
    )

    assert expected in result.answer.answer
    if status == "need_info":
        assert result.answer.behavior == "clarify"
        assert not result.answer.citations
    else:
        assert result.answer.behavior == "answer"
        assert result.answer.citations[0].ref == "price:fixture"
        if mixed:
            assert "**Bảo hành pin**" in result.answer.answer
            assert "Pin được bảo hành dài hạn. Áp dụng cho chủ xe đầu tiên [2]." in (
                result.answer.answer
            )
            assert result.answer.citations[1].doc_id == "fx-vf8-2024-manual-vi"
        else:
            assert len(result.answer.citations) == 1
    if details.get("complete") is False:
        assert "lệ phí cấp biển số" in result.answer.answer
        assert "chi phí lăn bánh đầy đủ là" not in result.answer.answer.lower()


@pytest.mark.parametrize(
    ("outcome", "expected_behavior", "expected_message"),
    [
        # Không có nguồn: giữ câu của LLM (bỏ hậu kiểm), marker không hợp lệ bị xoá
        ("empty", "answer", "Xem hướng dẫn."),
        ("failed", "answer", "Xem hướng dẫn."),
        ("prefetch_failed", "answer", "Xem hướng dẫn [1]."),
        ("tool_search_failed", "answer", "Xem hướng dẫn [1]."),
        ("ok", "answer", "Xem hướng dẫn [1]."),
    ],
)
def test_lookup_failure_and_empty_results_have_distinct_outcomes(
    outcome, expected_behavior, expected_message
):
    from src.core.errors import RetrievalError

    question = "Hướng dẫn kiểm tra áp suất lốp VF 8 ở đâu?"
    rewritten_query = "kiểm tra áp suất lốp"

    class ScenarioRetriever(FakeRetriever):
        def search(self, query, top_k=5, filters=None):
            if (
                outcome == "failed"
                or (outcome == "prefetch_failed" and query == question)
                or (outcome == "tool_search_failed" and query == rewritten_query)
            ):
                raise RetrievalError("Chi tiết kết nối nội bộ")
            if outcome == "empty":
                return []
            return super().search(query, top_k, filters)

    llm = ScriptedLLM(
        _search({"query": rewritten_query}),
        _final_json("answer", "Xem hướng dẫn [1]."),
    )
    result = _run(llm, ScenarioRetriever(load_retrieved()[:1]), question=question)

    assert result.answer.behavior == expected_behavior
    assert expected_message in result.answer.answer
    assert "Chi tiết kết nối nội bộ" not in str(result.trace)
    assert bool(result.answer.citations) == (outcome not in {"empty", "failed"})
    if outcome in {"failed", "prefetch_failed", "tool_search_failed"}:
        failures = [s for s in result.trace if s.get("status") == "error"]
        assert any(s.get("stage") in {"retrieval", "question_search"} for s in failures)
        assert any(s.get("code") == "internal" for s in failures)


@pytest.mark.parametrize("plus_complete", [False, True])
def test_road_cost_comparison_reports_completeness_per_version(plus_complete):
    from src.domain.tools import ToolResult, ToolSource
    from tests.unit.tool_fixtures import context

    class Registry(TableRegistry):
        def schemas(self):
            return [{"function": {"name": "estimate_on_road_cost"}}]

        def table(self, name, arguments, ctx):
            version = arguments["version"]
            complete = version == "Plus" and plus_complete
            source = ToolSource(
                kind="table",
                ref=f"price:{version}",
                title=version,
                doc_id=f"price-{version}",
                source_uri="https://example.org/price",
                locator="row",
                quote="Giá mẫu",
            )
            return ToolResult(
                status="ok",
                sources=[source],
                result={
                    "vehicle": {"version_name": version},
                    "total_known_vnd": 118000000 if version == "Eco" else 120000000,
                    "complete": complete,
                    "not_included": [] if complete else ["plate_fee"],
                },
            )

    calls = [
        ToolCall(
            id=version, name="estimate_on_road_cost", arguments=json.dumps({"version": version})
        )
        for version in ("Eco", "Plus")
    ]
    llm = ScriptedLLM(
        ChatTurn(text=None, tool_calls=calls, model="fake", input_tokens=1, output_tokens=1),
        _final_json(
            "answer", "Chi phí đầy đủ: Eco 118.000.000 đồng [1], Plus 120.000.000 đồng [2]."
        ),
    )

    result = run_agent(
        "VF 8 Eco và Plus lăn bánh bao nhiêu?",
        llm=llm,
        registry=Registry(FakeRetriever([])),
        documents=load_documents(),
        template="Test" + PROMPT_SECTIONS,
        prompt_version="test",
        config=AgentConfig(),
        vehicle_names=NAMES,
        offer_tables=True,
        tool_ctx=context(),
    )

    assert "Eco: **Tổng tạm tính: 118.000.000 đồng** [1]" in result.answer.answer
    plus_label = "Tổng chi phí lăn bánh" if plus_complete else "Tổng tạm tính"
    assert f"Plus: **{plus_label}: 120.000.000 đồng** [2]" in result.answer.answer
    assert result.answer.answer.count("Chưa tính: lệ phí cấp biển số") == (
        1 if plus_complete else 2
    )
    assert "Chi phí đầy đủ:" not in result.answer.answer
    assert [citation.ref for citation in result.answer.citations] == ["price:Eco", "price:Plus"]


def test_figure_without_image_is_offered_as_text_only():
    llm = ScriptedLLM(_search({"query": "đèn lốp"}), _final_with_figures("Đèn [1].", []))
    _run_with_figures(llm, [_figure()], lambda _: None)
    # Không có message ảnh: lượt tiếp theo nối thẳng sau kết quả tool
    assert llm.calls[1]["messages"][-1]["role"] == "tool"
    assert "p042-01" in llm.calls[1]["messages"][-1]["content"]
