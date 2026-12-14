"""Agent loop: `search_docs` + tool bảng giá/màu/ưu đãi/mô tả (docs/AGENT.md mục 2, 4).

Tool bảng (`TABLE_TOOLS`) chạy qua registry trên snapshot bảng nghiệp vụ; nguồn của chúng
dùng chung dãy marker [n] với chunk tài liệu. Tool bảng tra được mọi mẫu (vd. xe bot gợi ý khi
tư vấn); chỉ `search_docs` bị giới hạn theo mẫu người dùng nêu.

LLM tự viết lại query, tách câu cần nhiều dữ kiện thành nhiều lần tìm, rồi kết thúc bằng tool
`final_answer` (JSON `{behavior, answer, figures}`): trả lời có citation [n], hỏi lại hoặc từ chối.
Lượt cuối bị ép gọi `final_answer`. Hình không được mô tả: kết quả tìm kèm danh sách hình của các
chunk chú thích và hình cùng trang/mục (chú giải đọc bằng code nếu có), ảnh gửi sau; LLM chỉ chọn
mã hình và số (hoặc cả hình đã thấy ảnh), code kiểm tra rồi tự viết câu "Xem số X trên hình …".
Mẫu xe chỉ lấy từ lời người dùng (code nhận diện theo danh mục xe của snapshot) và code áp vào
filter; người dùng chưa nêu xe thì chỉ tìm tài liệu dùng chung. Giới hạn bước, số tool call và
chống lặp cũng là code, không phải lời dặn trong prompt.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.agent.answer import (
    FINAL_ANSWER_TOOL,
    FinalAnswer,
    partial_road_cost,
    road_cost_answer,
    strip_fence,
)
from src.agent.calls import Scope, question_search_filters, timed_search
from src.agent.figures import FigureCatalog, FigureCitation, IconCitation, cite_icons
from src.agent.messages import AgentPrompt, search_docs_tool
from src.agent.policy import policy
from src.agent.state import AgentRun, AgentStep
from src.agent.tool_steps import finish_calls, start_calls
from src.agent.vehicles import detect_model_year, detect_models
from src.core.config import AgentConfig
from src.core.errors import LLMError
from src.domain.citations import Answer, Usage
from src.domain.documents import RetrievedChunk
from src.domain.figures import Figure
from src.domain.tools import ToolContext
from src.generation.citation import parse_answer
from src.generation.llm.openai_compat import OpenAICompatibleLLM

if TYPE_CHECKING:
    from src.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

# no_final: hết lượt mà LLM không gửi được kết quả (final_answer hỏng ở lượt cuối, hoặc
# provider bỏ qua tool_choice bắt buộc). timeout: hết total_timeout_s. budget: ép final_answer vì
# tới 80% max_total_tokens. policy: policy() chặn trước khi gọi LLM.
StopReason = Literal["final", "max_steps", "no_final", "timeout", "budget", "policy"]
NO_FINAL_ANSWER = (
    "Chưa tạo được câu trả lời trong giới hạn xử lý; vui lòng hỏi lại hoặc diễn đạt cụ thể hơn."
)
TIMEOUT_ANSWER = "Đã hết thời gian xử lý câu hỏi; vui lòng hỏi lại hoặc diễn đạt cụ thể hơn."
_BUDGET_RATIO = 0.8  # Phần max_total_tokens được dùng trước khi ép trả lời
OutputFormat = Literal["json", "text"]  # json: qua final_answer; text: LLM trả văn bản thường
# Tool bảng agent được dùng (registry còn tool khác cho /tools); thứ tự = thứ tự đưa cho LLM
TABLE_TOOLS = (
    "get_vehicle_info",
    "filter_vehicles",
    "estimate_on_road_cost",
    "estimate_installment",
    "find_location",
    "maintenance_schedule",
)
SAFETY_TOOLS = {"find_location"}  # Nhánh safety: chỉ tìm tài liệu và xưởng/cứu hộ


class AgentResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    answer: Answer
    figures: list[FigureCitation] = Field(default_factory=list)
    icons: list[IconCitation] = Field(default_factory=list)  # Icon trong answer và trích dẫn
    steps: list[AgentStep]
    stop_reason: StopReason
    llm_calls: int
    output_format: OutputFormat = "json"
    # Mã hiển thị → figure_id của mọi hình đã liệt kê cho LLM (trước khi LLM chọn)
    figures_offered: dict[str, str] = Field(default_factory=dict)
    # Lựa chọn thô của LLM trong final_answer, trước khi code kiểm tra
    figures_requested: list[dict[str, str | None]] = Field(default_factory=list)
    # Từng bước theo docs/AGENT.md mục 7: llm, tool, search câu hỏi gốc, ảnh gửi kèm, post_check
    trace: list[dict[str, Any]] = Field(default_factory=list)
    tool_outputs: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def run_agent(
    question: str,
    *,
    llm: OpenAICompatibleLLM,
    registry: ToolRegistry,
    tool_ctx: ToolContext,
    documents: Mapping[str, Mapping],
    template: str,
    prompt_version: str,
    config: AgentConfig,
    vehicle_names: Mapping[str, list[str]],
    figures: Sequence[Figure] = (),
    read_image: Callable[[str], tuple[bytes, str] | None] | None = None,
    offer_tables: bool = False,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    trace_sink: list[dict[str, Any]] | None = None,
) -> AgentResult:
    """Chạy loop cho một câu hỏi độc lập (không có lịch sử hội thoại).
    `vehicle_names`: model → tên và alias (danh mục xe của snapshot), để nhận diện xe trong lời
    người dùng.
    `figures`: hình của các tài liệu (bảng figures); hình có chú giải được đưa kèm kết quả tìm.
    `read_image`: `Figure.image_path` → (bytes, media type) hoặc None khi thiếu file; có thì gửi
    kèm ảnh của các hình vừa liệt kê (hình thiếu ảnh chỉ còn chú giải chữ).
    `registry` + `tool_ctx`: registry tool và ngữ cảnh request; `search_docs` của registry là
    đường tìm tài liệu duy nhất, loop chỉ chọn phạm vi tìm (`plan_call`). `offer_tables`: LLM được
    gọi thêm `TABLE_TOOLS` (nhánh safety chỉ `SAFETY_TOOLS`); False thì chỉ có `search_docs`.

    Lỗi LLM (`LLMError`) nổi lên cho caller; lỗi truy xuất được ghi theo từng lần tra,
    giữ các bằng chứng còn dùng được trong cùng lượt.
    """
    start = time.perf_counter()
    trace: list[dict[str, Any]] = trace_sink if trace_sink is not None else []
    prompt = AgentPrompt.parse(template)
    branch, policy_answer = policy(question)
    trace.append({"type": "policy", "branch": branch, "i": 0})
    if branch == "outside":
        return AgentResult(
            answer=Answer(
                question=question,
                answer=policy_answer,
                behavior="abstain",
                llm_model=llm.model,
                prompt_version=prompt_version,
                latency_ms=int((time.perf_counter() - start) * 1000),
            ),
            steps=[],
            stop_reason="policy",
            llm_calls=0,
            output_format="text",
            trace=trace,
        )
    user_models = detect_models([question], vehicle_names)
    model_year = detect_model_year(question, vehicle_names)
    scope = Scope.of(user_models, documents, model_year)
    table_names: set[str] = set()
    tools = [search_docs_tool(scope.doc_types)]
    if offer_tables:
        allowed = SAFETY_TOOLS if branch == "safety" else set(TABLE_TOOLS)
        offered = [s for s in registry.schemas() if s["function"]["name"] in allowed]
        tools += sorted(offered, key=lambda s: TABLE_TOOLS.index(s["function"]["name"]))
        table_names = {s["function"]["name"] for s in offered}
    tools.append(FINAL_ANSWER_TOOL)
    today = tool_ctx.as_of.strftime("%d/%m/%Y")
    run = AgentRun(
        question=question,
        prompt=prompt,
        llm=llm,
        registry=registry,
        tool_ctx=tool_ctx,
        config=config,
        scope=scope,
        tools=tools,
        table_names=table_names,
        catalog=FigureCatalog(figures),
        pool=ThreadPoolExecutor(max_workers=max(config.max_tool_calls, 1) + 1),
        emit=on_event or (lambda event: None),
        deadline=start + config.total_timeout_s,
        trace=trace,
        messages=[
            prompt.system(
                user_models=user_models, today=today, branch=branch, table_names=table_names
            ),
            {"role": "user", "content": question},
        ],
        served_model=llm.model,
        documents=documents,
    )
    # Tìm bằng nguyên câu hỏi song song với lượt LLM đầu (không cần chờ LLM): giữ được từ ngữ
    # và đơn vị mà query viết lại có thể bỏ mất. Kết quả gộp vào lần search_docs đầu tiên.
    if question_filters := question_search_filters(scope):
        run.question_search = run.pool.submit(
            timed_search, registry, tool_ctx, question, config.top_k, question_filters
        )
    final, text, stop_reason = _loop(run, read_image)
    evidence = run.evidence

    # Những lần hỏi bổ sung đầu vào có thể dẫn đến cùng một dự toán.
    has_other_tools = any(step.tool != "estimate_on_road_cost" for step in run.steps)
    guarded_estimate = None
    if (
        run.road_estimate is not None
        and not has_other_tools
        and len(run.road_estimates) <= 1
        and (final or text)
        and stop_reason != "timeout"
    ):
        if final:
            proposed_behavior = final.behavior
        else:
            proposed_behavior, _, _ = parse_answer(text, evidence, documents)
        guarded_estimate = road_cost_answer(run.road_estimate, run.markers, proposed_behavior)

    if guarded_estimate:
        guard_behavior, guard_text = guarded_estimate
        behavior, answer, citations = parse_answer(guard_text, evidence, documents, guard_behavior)
        trace.append({"type": "guardrail", "rule": "road_cost_completeness"})
    elif final:
        behavior, answer, citations = parse_answer(
            final.answer, evidence, documents, behavior=final.behavior
        )
    elif text:
        behavior, answer, citations = parse_answer(text, evidence, documents)
    elif stop_reason == "timeout":
        behavior, answer, citations = "abstain", TIMEOUT_ANSWER, []
    else:
        logger.warning("agent dừng không có kết quả sau %d lượt LLM", run.llm_calls)
        behavior, answer, citations, stop_reason = "abstain", NO_FINAL_ANSWER, [], "no_final"
    if (
        behavior == "answer"
        and (has_other_tools or len(run.road_estimates) > 1)
        and any(estimate.result.get("complete") is False for estimate in run.road_estimates)
    ):
        road_behavior, road_text = partial_road_cost(answer, run.road_estimates, run.markers)
        behavior, answer, citations = parse_answer(road_text, evidence, documents, road_behavior)
        trace.append({"type": "guardrail", "rule": "road_cost_completeness"})
    if behavior == "abstain" and not evidence and stop_reason != "timeout":
        lookup_events = [entry for entry in trace if entry["type"] in {"search", "tool"}]
        if any(entry.get("code") in {"internal", "timeout"} for entry in lookup_events):
            answer = "Chưa thể xác minh thông tin ở lượt này do lỗi tra cứu. Bạn có thể thử lại."
        elif any(entry.get("status") == "no_data" for entry in lookup_events):
            answer = "Chưa tìm thấy dữ liệu có nguồn phù hợp để trả lời câu hỏi này."
    context = [e for e in evidence if isinstance(e, RetrievedChunk)]
    answer, icons = cite_icons(answer, [c.quote for c in citations], context)
    cited_figures = (
        run.catalog.resolve(final.figures)
        if final and behavior == "answer" and not guarded_estimate
        else []
    )
    if cited_figures:
        refs = "; ".join(
            f"số {f.callout} trên hình {f.label}" if f.callout else f"hình {f.label}"
            for f in cited_figures
        )
        answer = f"{answer}\n\nXem {refs}."
    trace.append(
        {
            "type": "post_check",
            "behavior": behavior,
            "citations": [c.marker for c in citations],
            "figures_requested": [r.model_dump() for r in final.figures] if final else [],
            "figures": [f.label + (f"#{f.callout}" if f.callout else "") for f in cited_figures],
        }
    )
    for i, entry in enumerate(trace):
        entry["i"] = i
    return AgentResult(
        answer=Answer(
            question=question,
            answer=answer,
            behavior=behavior,
            citations=citations,
            context=context,
            llm_model=run.served_model,
            prompt_version=prompt_version,
            usage=Usage(input_tokens=run.input_tokens, output_tokens=run.output_tokens),
            latency_ms=int((time.perf_counter() - start) * 1000),
        ),
        steps=run.steps,
        stop_reason=stop_reason,
        llm_calls=run.llm_calls,
        output_format="json" if final else "text",
        figures=cited_figures,
        icons=icons,
        figures_offered=run.catalog.offered(),
        figures_requested=[r.model_dump() for r in final.figures] if final else [],
        trace=trace,
        tool_outputs=run.tool_outputs,
    )


def _loop(
    run: AgentRun, read_image: Callable[[str], tuple[bytes, str] | None] | None
) -> tuple[FinalAnswer | None, str | None, StopReason]:
    """Các lượt LLM ↔ tool tới khi có final_answer, văn bản thường, hoặc chạm giới hạn."""
    config = run.config
    final: FinalAnswer | None = None
    text: str | None = None
    stop_reason: StopReason = "final"
    try:
        for step in range(config.max_steps):
            remaining = run.remaining()
            if remaining <= 0:
                stop_reason = "timeout"
                break
            over_budget = (
                run.input_tokens + run.output_tokens >= _BUDGET_RATIO * config.max_total_tokens
            )
            forced = (
                step == config.max_steps - 1
                or run.tool_calls >= config.max_tool_calls
                or over_budget
            )
            if forced and step > 0:
                run.messages.append({"role": "user", "content": run.prompt.sections["final_note"]})
                stop_reason = "budget" if over_budget else "max_steps"
            run.emit({"type": "status", "status": "llm", "label": "Đang phân tích câu hỏi"})
            try:
                turn = run.chat(forced=forced, timeout=remaining, stage="llm_chat")
            except LLMError:
                if run.remaining() > 0:
                    raise
                stop_reason = "timeout"  # Lượt LLM bị cắt bởi deadline của request
                break
            run.served_model = turn.model
            if not turn.tool_calls:
                # LLM viết JSON của final_answer vào text thay vì gọi tool: nhận như final_answer
                # (không thì clarify bị đọc thành answer không citation và thành abstain)
                try:
                    final = FinalAnswer.model_validate_json(strip_fence(turn.text or ""))
                except ValidationError:
                    text = turn.text  # Văn bản thường: parse kiểu tiền tố cũ
                break
            final_call = next((c for c in turn.tool_calls if c.name == "final_answer"), None)
            final_error = None
            if final_call is not None:
                try:
                    final = FinalAnswer.model_validate_json(final_call.arguments)
                    break
                except ValidationError as e:
                    final_error = f"Lỗi: final_answer không hợp lệ: {e.errors(include_url=False)}"
                    if forced:
                        break
            run.messages.append(
                {
                    "role": "assistant",
                    "content": turn.text,
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {"name": c.name, "arguments": c.arguments},
                        }
                        | ({"extra_content": c.extra_content} if c.extra_content else {})
                        for c in turn.tool_calls
                    ],
                }
            )
            finish_calls(run, start_calls(run, turn.tool_calls, final_call, final_error))
            # Message tool chỉ nhận chữ: ảnh của hình mới liệt kê đi trong một message user sau đó
            images = (
                run.catalog.take_images(read_image, run.prompt.sections["figure_images"])
                if read_image
                else None
            )
            if images:
                labels, message = images
                run.messages.append(message)
                run.trace.append({"type": "images", "figures": labels})
    except FutureTimeout:
        stop_reason = "timeout"  # Lần tìm chưa xong khi hết deadline
    finally:
        # Lần tìm câu hỏi gốc chưa dùng (vd. LLM hỏi lại ngay) không cần chờ
        run.pool.shutdown(wait=False, cancel_futures=True)
    return final, text, stop_reason
