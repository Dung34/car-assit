"""Parser profile `brochure_vlm`: đọc brochure PDF bằng VLM rồi đưa vào pipeline chunk chung.

`ingest_brochure` ghi kết quả và checkpoint từng call vào `out_root/<doc_id>/` (chạy lại không gọi
lại VLM cho trang đã đọc). `text.md` có mốc `<!-- trang N -->`; mỗi trang thành một `PageText` có
số trang để trích dẫn. specs.json ở cùng thư mục là ứng viên bảng thông số, chưa tự vào DB.

Cách cắt (StructuredChunker cắt theo `blocks`, lặp lại `header` ở mỗi chunk):
- Trang vừa một chunk giữ nguyên cả trang: mỗi trang brochure thường là một chủ đề.
- Trang dài: chữ gom theo mục `###` tới `max_chars`; bảng thông số (bảng markdown VLM xuất ra,
  dòng `|`) cắt theo dòng, mỗi chunk lặp lại tiêu đề trang, tên mục và dòng tiêu đề cột.
"""

from __future__ import annotations

import re
from pathlib import Path

from src.domain.documents import Document, PageText, ParsedDocument, SourceFormat, TextBlock
from src.ingestion.brochure.pipeline import ingest_brochure
from src.ingestion.brochure.vlm import GeminiPageReader
from src.ingestion.errors import IngestionError

PAGE_MARK = re.compile(r"^<!-- trang (\d+) -->$", re.MULTILINE)
HEADING = re.compile(r"^#{2,3}\s+(.+)$", re.MULTILINE)
TABLE_SEPARATOR = re.compile(r"^\|\s*:?-{3,}")


def _sections(text: str) -> list[tuple[str, str]]:
    """Tách trang theo dòng `## `/`### `: [(dòng tiêu đề hoặc "", nội dung)]."""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        if line.startswith(("## ", "### ")):
            sections.append((line.strip(), []))
        else:
            sections[-1][1].append(line)
    return [(heading, "\n".join(lines).strip()) for heading, lines in sections]


def _segments(body: str) -> list[list[str]]:
    """Nội dung một mục → các đoạn liên tiếp: bảng (dòng `|`) hoặc chữ (mỗi đoạn văn một dòng)."""
    segments: list[list[str]] = []
    for line in body.splitlines():
        if not line.strip() or line.startswith("<!--"):  # Mốc trang nối tiếp của bảng nhiều trang
            continue
        is_table = line.startswith("|")
        if not segments or segments[-1][0].startswith("|") != is_table:
            segments.append([])
        segments[-1].append(line.strip())
    return segments


def _blocks(text: str) -> list[TextBlock]:
    """Trang dài → khối chữ (mỗi mục một dòng mở đầu bằng tiêu đề của nó; chunker gom các mục
    ngắn liền nhau tới giới hạn) và khối bảng (mỗi dòng bảng một dòng; header gồm tiêu đề `##`,
    tên mục `###` và dòng tiêu đề cột)."""
    blocks: list[TextBlock] = []
    prose: list[str] = []
    title = ""  # Tiêu đề `##` gần nhất
    pending: list[str] = []  # Tiêu đề chưa xuất hiện trong chunk nào

    def flush() -> None:
        if prose:
            blocks.append(TextBlock(header="", rows=list(prose)))
            prose.clear()

    for heading, body in _sections(text):
        if heading.startswith("## "):
            title, pending = heading, [heading]
        elif heading:
            pending.append(heading)
        for segment in _segments(body):
            if not segment[0].startswith("|"):
                prose.append("\n\n".join([*pending, *segment]))
                pending = []
                continue
            flush()
            has_columns = len(segment) > 1 and TABLE_SEPARATOR.match(segment[1])
            columns, rows = (segment[:2], segment[2:]) if has_columns else ([], segment)
            section = heading if heading.startswith("### ") else ""
            context = "\n".join(filter(None, (title, section, *columns)))
            blocks.append(TextBlock(header=context, rows=rows))
            pending = []
    if pending:
        prose.append("\n\n".join(pending))  # Tiêu đề cuối trang không có nội dung (vd. cạnh hình)
    flush()
    return blocks


def split_pages(markdown: str, max_chars: int) -> list[PageText]:
    """text.md → một PageText mỗi trang (giữ cả trang trống: PDF phải đủ trang theo thứ tự vật lý);
    tiêu đề đầu trang làm đường dẫn mục. Trang không có mốc (VLM không đọc ra chữ, vd. trang toàn
    ảnh) thành trang rỗng. Trang dài hơn `max_chars` tách thành khối (xem docstring module)."""
    parts = PAGE_MARK.split(markdown)
    marked = zip(parts[1::2], parts[2::2], strict=True)
    texts = {int(number): body.strip() for number, body in marked}
    pages = []
    for number in range(1, max(texts, default=0) + 1):
        text = texts.get(number, "")
        heading = HEADING.search(text)
        if not text:
            blocks = []
        elif len(text) < max_chars:
            blocks = [TextBlock(header="", rows=[text])]
        else:
            blocks = _blocks(text)
        pages.append(
            PageText(
                page=number,
                section_path=[heading.group(1).strip()] if heading else [],
                text=text,
                blocks=blocks,
            )
        )
    return pages


class BrochureVLMParser:
    formats = (SourceFormat.PDF,)

    def __init__(self, reader: GeminiPageReader, out_root: Path, max_chars: int) -> None:
        self.reader = reader
        self.out_root = out_root
        self.max_chars = max_chars  # = chunk_size: trang vừa một chunk thì giữ nguyên

    def parse(self, path: Path, document: Document) -> ParsedDocument:
        out_dir = self.out_root / document.doc_id
        run = ingest_brochure(path, out_dir, self.reader)
        totals = run["totals"]
        if totals["failed_pages"] or totals["missing_tables"]:
            raise IngestionError(
                f"VLM đọc lỗi {totals['failed_pages']} trang, thiếu {totals['missing_tables']} "
                "bảng; chạy lại để đọc tiếp"
            )
        pages = split_pages((out_dir / "text.md").read_text(encoding="utf-8"), self.max_chars)
        if not any(page.text for page in pages):
            raise IngestionError("VLM không đọc được chữ nào từ brochure")
        return ParsedDocument(document=document, pages=pages)
