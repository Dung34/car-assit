"""Cắt theo khối của parser: gom dòng tới `chunk_size`, mỗi chunk lặp lại `header` của khối."""

import re
import textwrap
from collections.abc import Iterator
from dataclasses import dataclass

from src.domain.documents import PageText, TextBlock
from src.ingestion.chunkers.fixed import FixedSizeChunker

SENTENCE_END = re.compile(r"(?<=[.;:!?])\s+")


def _pieces(row: str, limit: int) -> list[str]:
    """Dòng quá dài tách ở cuối câu; câu vẫn quá dài mới tách ở dấu cách, không cắt giữa từ."""
    if len(row) <= limit:
        return [row]
    return [
        line
        for sentence in SENTENCE_END.split(row)
        for line in textwrap.wrap(sentence, limit, break_long_words=False)
    ]


@dataclass(frozen=True)
class StructuredChunker(FixedSizeChunker):
    name = "structured"

    def configuration(self) -> dict[str, str | int]:
        return super().configuration() | {
            "processing_version": (
                "pymupdf-repeated-margins-om-orphan-heading-markdown-blocks-pii-v8"
            ),
            "boundary": "page_and_block",
        }

    def _block_contents(self, block: TextBlock) -> Iterator[str]:
        limit = max(self.chunk_size - len(block.header) - 1, self.chunk_size // 2)
        lines: list[str] = []
        length = 0
        for row in block.rows:
            for piece in _pieces(row, limit):
                if lines and length + len(piece) + 1 > limit:
                    yield "\n".join(filter(None, (block.header, *lines)))
                    lines, length = [], 0
                lines.append(piece)
                length += len(piece) + 1
        if lines:
            yield "\n".join(filter(None, (block.header, *lines)))

    def _contents(self, page: PageText) -> Iterator[str]:
        if not page.blocks:  # Trang/mục không có khối (vd. chỉ có heading): cắt như fixed
            yield from super()._contents(page)
        for block in page.blocks:
            yield from self._block_contents(block)
