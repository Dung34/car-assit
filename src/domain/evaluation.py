"""Schema dataset câu hỏi và run file retrieval (docs/EVALUATION.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.domain.citations import Behavior
from src.domain.documents import DOC_ID_PATTERN, SECTION_ID_PATTERN, RetrievalMethod, evidence_unit

TaskGroup = Literal[
    "manual",
    "compare",
    "price",
    "warranty",
    "maintenance",
    "multi_hop",
    "missing_info",
    "out_of_scope",
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Evidence(_Frozen):
    """Vị trí bằng chứng ổn định, không phụ thuộc chunk size."""

    doc_id: str = Field(pattern=DOC_ID_PATTERN)
    page: int | None = Field(default=None, ge=1)
    section: str | None = None  # Heading cấp 1 của Markdown khi không có trang
    section_id: str | None = Field(default=None, pattern=SECTION_ID_PATTERN)
    quote: str | None = None  # Câu gốc, copy nguyên văn (NFC) để người review đối chiếu

    def unit(self) -> str:
        return evidence_unit(
            self.doc_id, page=self.page, section=self.section, section_id=self.section_id
        )


class EvalQuestion(_Frozen):
    """Một dòng trong evals/datasets/*.jsonl."""

    id: str = Field(pattern=r"^q-[a-z_]+-\d{3}$")
    question: str
    task_group: TaskGroup
    snapshot_id: str
    expected_behavior: Behavior
    reference_answer: str | None = None
    rubric: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)  # Rỗng khi expected_behavior = abstain
    split: Literal["dev", "test"]
    labeler: str
    reviewer: str


MAX_RUN_HITS = 50  # Số hit tối đa mỗi câu trong run file; RetrievalConfig.top_k không được vượt quá


class RunHit(_Frozen):
    rank: int = Field(ge=1)
    chunk_id: str
    doc_id: str
    score: float
    evidence_units: list[str]


class RunRecord(_Frozen):
    """Một dòng run file: Retrieval ghi, Evaluation đọc (evals/results/runs/)."""

    qid: str
    method: RetrievalMethod
    snapshot_id: str
    config_hash: str
    hits: list[RunHit] = Field(max_length=MAX_RUN_HITS)
    latency_ms: int = Field(ge=0)
