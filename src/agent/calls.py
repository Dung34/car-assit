"""Kiểm tra và chạy tool call của LLM trong phạm vi câu hỏi (mẫu xe người dùng nêu, chống lặp)."""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError

from src.agent.messages import SearchDocsArgs
from src.core.config import AgentConfig
from src.domain.catalog import same_model
from src.domain.documents import RetrievedChunk, SearchFilter
from src.domain.tools import ToolContext, ToolError, ToolResult

if TYPE_CHECKING:
    from src.tools.registry import ToolRegistry


MODEL_TOOLS = {"get_vehicle_info", "estimate_on_road_cost", "estimate_installment"}


class Scope(BaseModel):
    """Phạm vi tìm của một câu hỏi, do code quyết định từ lời người dùng."""

    user_models: list[str]  # Mẫu xe người dùng đã nêu
    model_year: int | None = None  # Đời xe người dùng nêu (chỉ dùng khi nêu một mẫu)
    with_docs: set[str]  # Mẫu có tài liệu trong snapshot
    shared_ids: list[str]  # Tài liệu dùng chung mọi xe
    doc_types: list[str]  # Loại tài liệu có trong snapshot

    @classmethod
    def of(
        cls,
        user_models: list[str],
        documents: Mapping[str, Mapping[str, Any]],
        model_year: int | None = None,
    ) -> Scope:
        """Xe có tài liệu và tài liệu dùng chung, theo danh sách xe áp dụng (docs/DATA.md).

        Tài liệu đã đăng ký family: scope `vehicle` thuộc các xe trong `applies_to` (kể cả tài
        liệu nhiều xe), scope khác dùng chung. Tài liệu cũ chưa đăng ký: theo cột `model`.
        """
        with_docs: set[str] = set()
        shared_ids = []
        for doc_id, doc in documents.items():
            if doc.get("scope") == "vehicle":
                with_docs.update(row["name"] for row in doc.get("applies_to", []))
            elif doc.get("scope") is None and doc.get("model"):
                with_docs.add(doc["model"])
            else:
                shared_ids.append(doc_id)
        return cls(
            user_models=user_models,
            model_year=model_year,
            with_docs=with_docs,
            shared_ids=sorted(shared_ids),
            doc_types=sorted({d["doc_type"] for d in documents.values() if d.get("doc_type")}),
        )


@dataclass(frozen=True)
class Plan:
    """Tool call đã kiểm tra: có `error` thì trả lỗi cho LLM, không thì tìm `query`."""

    name: str
    arguments: dict[str, Any]
    query: str = ""
    filters: SearchFilter | None = None
    error: str | None = None


def plan_call(
    name: str,
    raw_arguments: str,
    call_number: int,
    seen: Counter[str],
    config: AgentConfig,
    scope: Scope,
    table_names: set[str] | frozenset[str] = frozenset(),
) -> Plan:
    """Kiểm tra một tool call và chọn filter; không raise với input sai."""
    try:
        arguments = json.loads(raw_arguments)
    except json.JSONDecodeError:
        arguments = {}
    if not isinstance(arguments, dict):
        arguments = {}

    def fail(message: str) -> Plan:
        return Plan(name, arguments, error=message)

    if name != "search_docs" and name not in table_names:
        return fail(f"không có tool {name}")
    if call_number > config.max_tool_calls:
        return fail("đã hết lượt gọi tool; hãy trả lời từ kết quả đã có")
    if name in table_names:
        return plan_table(name, arguments, seen, config, scope)
    try:
        args = SearchDocsArgs.model_validate(arguments)
    except ValidationError as e:
        return fail(f"input không hợp lệ: {e.errors(include_url=False)}")
    unknown = sorted({str(t) for t in args.doc_types or []} - set(scope.doc_types))
    if unknown:
        return fail(f"không có loại tài liệu {unknown}; các loại có: {scope.doc_types}")
    user_models = scope.user_models
    versions = args.include_old_versions
    if not user_models:
        if args.model is not None or args.model_year is not None:
            return fail(
                "người dùng chưa nêu mẫu xe, không được tự chọn xe hay đời xe; bỏ `model`, "
                "`model_year` để tìm tài liệu dùng chung, hoặc hỏi lại người dùng mẫu xe"
            )
        filters = SearchFilter(
            doc_ids=scope.shared_ids, doc_type=args.doc_types, all_versions=versions
        )
    else:
        if len(user_models) == 1:
            model = user_models[0]  # Một xe: luôn lọc theo xe đó, bỏ qua `model` LLM truyền
        else:
            model = next((m for m in user_models if args.model and same_model(m, args.model)), None)
            if model is None:
                return fail(f"`model` phải là một trong các mẫu người dùng nêu: {user_models}")
        if not any(same_model(model, m) for m in scope.with_docs):
            return fail(f"chưa có tài liệu cho mẫu {model}")
        # Đời xe người dùng ghi rõ thắng đời LLM đoán (một mẫu); nhiều mẫu thì LLM chọn theo lần tìm
        year = scope.model_year if len(user_models) == 1 and scope.model_year else args.model_year
        args = args.model_copy(update={"model": model, "model_year": year})
        filters = SearchFilter(
            model=model, model_year=year, doc_type=args.doc_types, all_versions=versions
        )
    key = args.model_dump_json()
    seen[key] += 1
    if seen[key] > config.max_same_call:
        return fail("đã tìm đúng truy vấn này; đổi cách diễn đạt hoặc trả lời")
    return Plan(name, args.model_dump(exclude_defaults=True), query=args.query, filters=filters)


def question_search_filters(scope: Scope) -> SearchFilter | None:
    """Filter cho lần tìm bằng câu hỏi gốc, cùng phạm vi search_docs; nhiều xe thì bỏ qua."""
    if not scope.user_models:
        return SearchFilter(doc_ids=scope.shared_ids) if scope.shared_ids else None
    if len(scope.user_models) == 1 and any(
        same_model(scope.user_models[0], m) for m in scope.with_docs
    ):
        return SearchFilter(model=scope.user_models[0], model_year=scope.model_year)
    return None  # Nhiều xe: để LLM tìm theo từng xe


def plan_table(
    name: str, arguments: dict[str, Any], seen: Counter[str], config: AgentConfig, scope: Scope
) -> Plan:
    """Tool bảng không giới hạn theo mẫu người dùng nêu (khác search_docs): dữ liệu bảng truy vấn
    đúng theo `model` nên không lẫn giữa các xe, và tư vấn chọn xe cần tra mẫu bot gợi ý.

    Người dùng nêu đúng một mẫu mà LLM bỏ trống `model` (tool trong `MODEL_TOOLS`) thì điền mẫu
    đó. Input còn lại do registry validate.
    """
    if name in MODEL_TOOLS and len(scope.user_models) == 1:
        model = scope.user_models[0]
        if name == "get_vehicle_info":
            refs = arguments.get("vehicles")
            if isinstance(refs, list):
                arguments = {
                    **arguments,
                    "vehicles": [
                        {**r, "model": model}
                        if isinstance(r, dict) and r.get("model") is None
                        else r
                        for r in refs
                    ],
                }
        elif arguments.get("model") is None:
            arguments = {**arguments, "model": model}
    key = json.dumps([name, arguments], sort_keys=True, ensure_ascii=False)
    seen[key] += 1
    if seen[key] > config.max_same_call:
        return Plan(name, arguments, error="đã tra đúng input này; dùng kết quả đã có")
    return Plan(name, arguments)


def timed_table(
    registry: ToolRegistry, plan: Plan, ctx: ToolContext
) -> tuple[ToolResult | ToolError, int]:
    start = time.perf_counter()
    return registry.call(plan.name, plan.arguments, ctx), elapsed_ms(start)


def timed_search(
    registry: ToolRegistry,
    ctx: ToolContext,
    query: str,
    top_k: int,
    filters: SearchFilter | None,
) -> tuple[list[RetrievedChunk] | ToolError, int]:
    """Tìm qua `search_docs` của registry trong phạm vi `filters` do `plan_call` chọn."""
    start = time.perf_counter()
    arguments: dict[str, Any] = {"query": query, "top_k": top_k}
    if filters is not None:
        arguments |= filters.model_dump(
            include={"model", "model_year", "doc_ids", "all_versions"}, exclude_defaults=True
        )
        if filters.doc_type:
            arguments["doc_types"] = filters.doc_type
    result = registry.call("search_docs", arguments, ctx)
    if isinstance(result, ToolError):
        return result, elapsed_ms(start)
    hits = [
        ctx.chunks[h["ref"]].model_copy(update={"rank": h["rank"], "score": h["score"]})
        for h in result.result.get("hits", [])
    ]
    return hits, elapsed_ms(start)


def elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
