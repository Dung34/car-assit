"""Trạng thái một lượt chạy agent, dùng chung giữa vòng LLM, tool và lượt sửa số."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from src.agent.answer import FORCE_FINAL
from src.agent.calls import Scope, elapsed_ms
from src.agent.figures import FigureCatalog
from src.agent.messages import AgentPrompt
from src.core.config import AgentConfig
from src.core.diagnostics import trace_operation
from src.domain.documents import RetrievedChunk
from src.domain.tools import ToolContext, ToolResult, ToolSource
from src.generation.llm.openai_compat import ChatTurn, OpenAICompatibleLLM

if TYPE_CHECKING:
    from src.tools.registry import ToolRegistry


class AgentStep(BaseModel):
    model_config = ConfigDict(frozen=True)

    tool: str
    arguments: dict[str, Any]
    markers: list[int] = Field(default_factory=list)  # Marker [n] của chunk/nguồn bảng trả về
    error: str | None = None
    question_markers: list[int] = Field(default_factory=list)  # Gộp từ lần tìm bằng câu hỏi gốc


@dataclass
class AgentRun:
    question: str
    prompt: AgentPrompt
    llm: OpenAICompatibleLLM
    registry: ToolRegistry
    tool_ctx: ToolContext
    config: AgentConfig
    scope: Scope
    tools: list[dict[str, Any]]
    table_names: set[str]
    catalog: FigureCatalog
    pool: ThreadPoolExecutor
    emit: Callable[[dict[str, Any]], None]
    deadline: float
    trace: list[dict[str, Any]]
    messages: list[dict[str, Any]]
    served_model: str
    documents: Mapping[str, Mapping[str, Any]]  # Danh mục tài liệu của snapshot (nhãn phiên bản)
    # Thứ tự = marker [n], dùng chung qua mọi bước: chunk tài liệu và nguồn bảng của tool
    evidence: list[RetrievedChunk | ToolSource] = field(default_factory=list)
    markers: dict[str, int] = field(default_factory=dict)  # chunk_id hoặc ref nguồn bảng → marker
    steps: list[AgentStep] = field(default_factory=list)
    seen: Counter[str] = field(default_factory=Counter)
    tool_outputs: list[dict[str, Any]] = field(default_factory=list)
    road_estimate: ToolResult | None = None  # Lần gọi estimate_on_road_cost cuối, kể cả lỗi
    road_estimates: list[ToolResult] = field(default_factory=list)  # Các lần trả `ok`
    question_search: Future | None = None  # Gộp vào lần search_docs đầu tiên
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    llm_calls: int = 0

    def remaining(self) -> float:
        return self.deadline - time.perf_counter()

    def chat(self, *, forced: bool, timeout: float, stage: str, **extra: Any) -> ChatTurn:
        """Một lượt LLM: cộng token và ghi trace `llm`; lỗi LLM nổi lên cho caller."""
        start = time.perf_counter()
        with trace_operation(self.trace, "llm", stage, call_number=self.llm_calls + 1, **extra):
            turn = self.llm.chat(
                self.messages,
                tools=self.tools,
                tool_choice=FORCE_FINAL if forced else "auto",
                max_tokens=self.config.max_output_tokens,
                timeout=timeout,
            )
        self.llm_calls += 1
        self.input_tokens += turn.input_tokens
        self.output_tokens += turn.output_tokens
        self.trace.append(
            {
                "type": "llm",
                "forced": forced,
                **extra,
                "input_tokens": turn.input_tokens,
                "output_tokens": turn.output_tokens,
                "latency_ms": elapsed_ms(start),
                "text": turn.text,
                "tool_calls": [{"name": c.name, "args": c.arguments} for c in turn.tool_calls],
            }
        )
        return turn
