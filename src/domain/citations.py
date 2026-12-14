"""Citation và Answer — đầu ra của generation, đầu vào của API/UI và evaluation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.domain.documents import RetrievedChunk

Behavior = Literal["answer", "clarify", "abstain"]
QUOTE_MAX_CHARS = 300


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Citation(_Frozen):
    """Trích dẫn ứng với marker [n] trong answer; n là vị trí 1-based trong context đưa cho LLM."""

    marker: int = Field(ge=1)
    chunk_id: str | None = None
    doc_id: str | None = None
    ref: str | None = None
    kind: str = "chunk"
    locator: str | None = None
    title: str
    page_start: int | None = None
    page_end: int | None = None
    section_path: list[str] = Field(default_factory=list)
    quote: str = Field(max_length=QUOTE_MAX_CHARS)  # Đoạn ngắn trích từ chunk.text
    source_uri: str
    version: str | None = None  # "bản my2022, hiệu lực 01/03/2022" (domain/versions.py)


class Usage(_Frozen):
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None


class Answer(_Frozen):
    """Kết quả một lượt hỏi đáp."""

    question: str
    answer: str  # Markdown, chứa marker dạng [1], [2]
    behavior: Behavior
    citations: list[Citation] = Field(default_factory=list)
    context: list[RetrievedChunk] = Field(default_factory=list)  # Chunk đã đưa vào prompt
    llm_model: str
    prompt_version: str  # vd. "answer.v2"
    usage: Usage = Usage()
    latency_ms: int = Field(ge=0)
