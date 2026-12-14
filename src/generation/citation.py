"""Ghép citation vào câu trả lời (docs/AGENT.md mục 6)."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence

from src.domain.citations import QUOTE_MAX_CHARS, Behavior, Citation
from src.domain.documents import RetrievedChunk
from src.domain.tools import ToolSource
from src.domain.versions import version_label

logger = logging.getLogger(__name__)

# Nhóm marker [1], [1, 3], [1-3]: LLM hay gộp dù prompt yêu cầu [1][3]. Bắt kèm khoảng
# trắng phía trước để xóa marker không để lại khoảng trắng thừa. Tối đa 2 chữ số: [2021]
# là nội dung (năm, mã), không phải marker.
MARKER = re.compile(r"([ \t]*)\[(\d{1,2}(?:\s*[,;–-]\s*\d{1,2})*)\]")
_NUMBER_OR_RANGE = re.compile(r"(\d+)(?:\s*[–-]\s*(\d+))?")
# Tiền tố đầu output, chịu hoa thường và markdown đậm/nghiêng (`**Clarify:**`)
_PREFIX = re.compile(r"\A[*_\s]*(clarify|abstain)[*_\s]*:[*_\s]*", re.IGNORECASE)
_PREFIX_BEHAVIORS: dict[str, Behavior] = {"clarify": "clarify", "abstain": "abstain"}


def _marker_numbers(group: str) -> list[int]:
    """`1, 3-4` → [1, 3, 4]."""
    numbers: list[int] = []
    for m in _NUMBER_OR_RANGE.finditer(group):
        start, end = int(m.group(1)), int(m.group(2) or m.group(1))
        numbers.extend(range(start, end + 1) if start <= end else (start, end))
    return numbers


def parse_answer(
    text: str,
    context: Sequence[RetrievedChunk | ToolSource],
    documents: Mapping[str, Mapping],
    behavior: Behavior | None = None,
) -> tuple[Behavior, str, list[Citation]]:
    """Output LLM → (behavior, answer, citations).

    `context`: nguồn theo thứ tự marker [n]; chunk tài liệu hoặc nguồn bảng của tool
    (`ToolSource`, vd. dòng giá/ưu đãi), dùng chung một dãy số.

    `behavior`: đã biết sẵn (vd. JSON của agent) thì dùng luôn; None thì đọc tiền tố
    `CLARIFY:`/`ABSTAIN:` trong text.

    `documents`: doc_id → thông tin nguồn (`title`, `source_uri`) từ snapshot; thiếu thì
    title = doc_id. Nhóm marker được tách về dạng `[1][3]`; marker ngoài 1..len(context)
    bị bỏ khỏi answer và ghi warning.
    """
    answer = text.strip()
    if behavior is None:
        behavior = "answer"
        if m := _PREFIX.match(answer):
            behavior, answer = _PREFIX_BEHAVIORS[m.group(1).lower()], answer[m.end() :].strip()

    valid: dict[int, None] = {}  # Giữ thứ tự xuất hiện, không trùng
    invalid: set[int] = set()

    def keep(m: re.Match[str]) -> str:
        kept = []
        for n in _marker_numbers(m.group(2)):
            if 1 <= n <= len(context):
                valid.setdefault(n)
                kept.append(f"[{n}]")
            else:
                invalid.add(n)
        return m.group(1) + "".join(kept) if kept else ""

    answer = MARKER.sub(keep, answer).strip()
    if invalid:
        logger.warning("bỏ marker ngoài khoảng 1..%d: %s", len(context), sorted(invalid))

    citations: list[Citation] = []
    for n in valid:
        item = context[n - 1]
        if isinstance(item, ToolSource):
            citations.append(
                Citation(
                    marker=n,
                    doc_id=item.doc_id,
                    ref=item.ref,
                    kind=item.kind,
                    locator=item.locator,
                    title=item.title,
                    page_start=item.page_start,
                    page_end=item.page_end,
                    quote=item.quote[:QUOTE_MAX_CHARS],
                    source_uri=item.source_uri,
                )
            )
            continue
        chunk = item.chunk
        source = documents.get(chunk.doc_id, {})
        citations.append(
            Citation(
                marker=n,
                chunk_id=chunk.chunk_id,
                doc_id=chunk.doc_id,
                title=source.get("title", chunk.doc_id),
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section_path=chunk.section_path,
                quote=chunk.text[:QUOTE_MAX_CHARS],
                source_uri=source.get("source_uri", ""),
                version=version_label(chunk.doc_id, source),
            )
        )

    return behavior, answer, citations
