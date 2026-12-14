"""Tool call của một lượt LLM: kiểm tra lần lượt, chạy song song, ghi bằng chứng và message tool."""

from __future__ import annotations

from concurrent.futures import Future

from src.agent.calls import Plan, plan_call, timed_search, timed_table
from src.agent.messages import TOOL_LABELS, format_result, format_table, number_hits, trace_hits
from src.agent.state import AgentRun, AgentStep
from src.core.diagnostics import trace_operation
from src.domain.documents import RetrievedChunk
from src.domain.ports import ToolCall
from src.domain.tools import ToolError, ToolResult

# Kết quả tool bảng gửi kèm câu trả lời cho UI (thẻ dữ kiện)
OUTPUT_TOOLS = {
    "get_vehicle_info",
    "estimate_on_road_cost",
    "estimate_installment",
    "filter_vehicles",
}
MAX_TOOL_OUTPUTS = 4

Planned = tuple[str, Plan, Future | None]


def start_calls(
    run: AgentRun, calls: list[ToolCall], final_call: ToolCall | None, final_error: str | None
) -> list[Planned]:
    """Kiểm tra input lần lượt (budget, chống lặp), rồi gửi các lần tra vào pool chạy song song."""
    planned: list[Planned] = []
    for call in calls:
        if call is final_call:
            planned.append((call.id, Plan(call.name, {}, error=final_error), None))
            continue
        run.tool_calls += 1
        plan = plan_call(
            call.name,
            call.arguments,
            run.tool_calls,
            run.seen,
            run.config,
            run.scope,
            run.table_names,
        )
        if plan.error is not None:
            future = None
        elif plan.name in run.table_names:
            future = run.pool.submit(timed_table, run.registry, plan, run.tool_ctx)
        else:
            future = run.pool.submit(
                timed_search, run.registry, run.tool_ctx, plan.query, run.config.top_k, plan.filters
            )
        planned.append((call.id, plan, future))
        if future is not None:  # Chỉ tên tool, không gửi đối số (có thể chứa PII)
            run.emit(
                {
                    "type": "status",
                    "status": "tool",
                    "tool": plan.name,
                    "label": TOOL_LABELS.get(plan.name, "Đang tra cứu dữ liệu"),
                }
            )
    return planned


def finish_calls(run: AgentRun, planned: list[Planned]) -> None:
    """Chờ từng lần tra theo thứ tự LLM gọi, ghi step/trace và message tool tương ứng."""
    for call_id, plan, future in planned:
        if future is None:
            content = _rejected(run, plan)
        elif plan.name in run.table_names:
            content = _table(run, call_id, plan, future)
        else:
            content = _search(run, plan, future)
        run.messages.append({"role": "tool", "tool_call_id": call_id, "content": content})


def _timeout(run: AgentRun) -> float:
    return max(run.remaining(), 0)


def _rejected(run: AgentRun, plan: Plan) -> str | None:
    if plan.name == "final_answer":
        return plan.error
    run.steps.append(AgentStep(tool=plan.name, arguments=plan.arguments, error=plan.error))
    run.trace.append(
        {
            "type": "tool",
            "name": plan.name,
            "status": "error",
            "args": plan.arguments,
            "error": plan.error,
        }
    )
    return f"Lỗi: {plan.error}"


def _table(run: AgentRun, call_id: str, plan: Plan, future: Future) -> str:
    with trace_operation(run.trace, "tool", "tool_call", name=plan.name, args=plan.arguments):
        result, latency_ms = future.result(timeout=_timeout(run))
    run.emit({"type": "status", "status": "tool_done", "tool": plan.name})
    if isinstance(result, ToolResult):
        if plan.name == "estimate_on_road_cost":
            run.road_estimate = result
            if result.status == "ok":
                run.road_estimates.append(result)
        if (
            result.status == "ok"
            and plan.name in OUTPUT_TOOLS
            and len(run.tool_outputs) < MAX_TOOL_OUTPUTS
        ):
            run.tool_outputs.append(
                {
                    "tool": plan.name,
                    "call_id": call_id,
                    "arguments": plan.arguments,
                    "result": result.result,
                    "warnings": result.warnings,
                    # Map nguồn rút gọn: dòng LLM không trích vẫn có link trên UI
                    "sources": {
                        s.ref: s.model_dump(
                            mode="json",
                            include={"title", "source_uri", "effective_date", "valid_to"},
                        )
                        for s in result.sources
                    },
                }
            )
    return _record_table(run, plan, result, latency_ms)


def _record_table(
    run: AgentRun, plan: Plan, result: ToolResult | ToolError, latency_ms: int
) -> str:
    """Đánh số nguồn bảng nối tiếp dãy [n], ghi step/trace, trả nội dung message tool."""
    if isinstance(result, ToolError):
        run.steps.append(AgentStep(tool=plan.name, arguments=plan.arguments, error=result.message))
        run.trace.append(
            {
                "type": "tool",
                "name": plan.name,
                "status": "error",
                "args": plan.arguments,
                "latency_ms": latency_ms,
                "error": result.message,
                "code": result.code,
            }
        )
        return f"Lỗi: {result.message}"
    source_markers: dict[str, int] = {}
    for source in result.sources:
        if source.ref not in run.markers:
            run.evidence.append(source)
            run.markers[source.ref] = len(run.evidence)
        source_markers[source.ref] = run.markers[source.ref]
    run.steps.append(
        AgentStep(tool=plan.name, arguments=plan.arguments, markers=list(source_markers.values()))
    )
    run.trace.append(
        {
            "type": "tool",
            "name": plan.name,
            "status": result.status,
            "args": plan.arguments,
            "latency_ms": latency_ms,
            "sources": [{"marker": n, "ref": ref} for ref, n in source_markers.items()],
        }
    )
    return format_table(plan.name, result, source_markers)


def _search(run: AgentRun, plan: Plan, future: Future) -> str:
    with trace_operation(run.trace, "tool", "retrieval", name=plan.name, args=plan.arguments):
        found, latency_ms = future.result(timeout=_timeout(run))
    lookup_error = found if isinstance(found, ToolError) else None
    hits = [] if isinstance(found, ToolError) else found
    run.emit({"type": "status", "status": "tool_done", "tool": plan.name})
    numbered = number_hits(hits, run.evidence, run.markers)
    run.trace.append(
        {
            "type": "tool",
            "name": plan.name,
            "status": "error" if lookup_error else ("ok" if hits else "no_data"),
            "args": plan.arguments,
            "latency_ms": latency_ms,
            "results": trace_hits(numbered),
            **(
                {"code": lookup_error.code, "stage": "retrieval", "error": lookup_error.message}
                if lookup_error
                else {}
            ),
        }
    )
    extra = _question_hits(run, numbered)
    run.steps.append(
        AgentStep(
            tool=plan.name,
            arguments=plan.arguments,
            markers=[n for n, _ in numbered + extra],
            question_markers=[n for n, _ in extra],
            error=lookup_error.message if lookup_error and not extra else None,
        )
    )
    shown = numbered + extra
    if lookup_error and not shown:
        return f"Lỗi: {lookup_error.message}"
    return format_result(shown, run.documents) + run.catalog.offer(shown)


def _question_hits(
    run: AgentRun, numbered: list[tuple[int, RetrievedChunk]]
) -> list[tuple[int, RetrievedChunk]]:
    """Gộp kết quả tìm bằng câu hỏi gốc vào lần search_docs đầu tiên; chunk đã hiện thì bỏ."""
    if run.question_search is None:
        return []
    with trace_operation(run.trace, "search", "question_search", source="question"):
        found, latency_ms = run.question_search.result(timeout=_timeout(run))
    run.question_search = None
    if isinstance(found, ToolError):
        run.trace.append(
            {
                "type": "search",
                "source": "question",
                "status": "error",
                "code": found.code,
                "stage": "question_search",
                "error": found.message,
                "latency_ms": latency_ms,
            }
        )
        return []
    shown = {hit.chunk.chunk_id for _, hit in numbered}
    extra = number_hits(
        [hit for hit in found if hit.chunk.chunk_id not in shown], run.evidence, run.markers
    )
    run.trace.append(
        {
            "type": "search",
            "source": "question",
            "query": run.question,
            "latency_ms": latency_ms,
            "results": trace_hits(number_hits(found, run.evidence, run.markers)),
            "added": [n for n, _ in extra],
        }
    )
    return extra
