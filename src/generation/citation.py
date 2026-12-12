"""Ghép citation vào câu trả lời, báo thiếu bằng chứng (DATA-CONTRACT mục 5)."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping

from src.domain.citations import QUOTE_MAX_CHARS, Behavior, Citation
from src.domain.documents import RetrievedChunk

logger = logging.getLogger(__name__)

# Nhóm marker [1], [1, 3], [1-3]: LLM hay gộp dù prompt yêu cầu [1][3]. Bắt kèm khoảng
# trắng phía trước để xóa marker không để lại khoảng trắng thừa. Tối đa 2 chữ số: [2021]
# là nội dung (năm, mã), không phải marker.
MARKER = re.compile(r"([ \t]*)\[(\d{1,2}(?:\s*[,;–-]\s*\d{1,2})*)\]")
_NUMBER_OR_RANGE = re.compile(r"(\d+)(?:\s*[–-]\s*(\d+))?")
NO_EVIDENCE = "Tài liệu hiện có không đủ bằng chứng để trả lời câu hỏi này."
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
    text: str, context: list[RetrievedChunk], documents: Mapping[str, Mapping]
) -> tuple[Behavior, str, list[Citation]]:
    """Output LLM → (behavior, answer, citations).

    `documents`: doc_id → thông tin nguồn (`title`, `source_uri`) từ snapshot; thiếu thì
    title = doc_id. Nhóm marker được tách về dạng `[1][3]`; marker ngoài 1..len(context)
    bị bỏ khỏi answer và ghi warning.
    """
    answer = text.strip()
    behavior: Behavior = "answer"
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
        chunk = context[n - 1].chunk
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
            )
        )

    if behavior == "answer" and not citations:
        # Câu trả lời không có bằng chứng thì không đưa cho người dùng; giữ trong log để phân tích
        logger.warning("answer không có citation hợp lệ, chuyển abstain: %.200s", answer)
        return "abstain", NO_EVIDENCE, []
    return behavior, answer, citations
