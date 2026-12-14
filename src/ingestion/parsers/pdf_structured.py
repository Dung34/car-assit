"""PDF parser giữ cấu trúc: text PyMuPDF không tách dấu, bỏ số trang, nội dung thành các khối.

Khác `PDFParser` (pypdf, giữ để tái lập chunk config `fixed`). Mỗi khối là một đoạn dưới cùng đề
mục, hoặc một nhóm của bảng; `header` mang ngữ cảnh (chương, đề mục, tiêu đề bảng), mỗi dòng tự
đủ nghĩa, nên cắt chunk ở đâu cũng không mất ngữ cảnh.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path

import pymupdf

from src.domain.documents import Document, PageText, ParsedDocument, TextBlock
from src.ingestion.errors import IngestionError
from src.ingestion.normalize import normalize_text
from src.ingestion.pdf_layout import LABEL, PageLayout, Table, analyze_page, cell_text, center

MATRIX_MIN_COLUMNS = 4  # Ít cột hơn là bảng khóa-giá trị, không có hàng tiêu đề
TITLE_WIDTH_RATIO = 2  # Ô rộng hơn 2 lần trung vị của hàng tiêu đề là tên hàng, không phải cột
SAME_TABLE_X_PT = 5  # Bảng sang trang giữ nguyên lề trái
HEADING_MAX_CHARS = 90
MARGIN_REPEAT_PAGES = 3  # Dòng sát mép lặp từ ngần này trang trở lên mới là header/footer
CAPTION_MAX_CHARS = 60  # Dòng ngắn ngay trên bảng là tên bảng (`Bảng mã lỗi`)
HEADING = re.compile(r"^(\d+(?:\.\d+)*)\.\s+\S")

Cells = list[tuple[pymupdf.Rect, str]]


@dataclass(frozen=True)
class _Header:
    lines: list[str]
    columns: Cells  # Cột giá trị: ô tiêu đề và tên
    x0: float


@dataclass
class _State:
    """Ngữ cảnh đọc nối qua các trang."""

    chapter: str = ""
    headings: list[tuple[int, str]] = field(default_factory=list)  # (cấp, đề mục) từ gốc tới lá
    empty_heading: str = ""  # Đề mục lá chưa có nội dung nào
    table_header: _Header | None = None  # Tiêu đề bảng cuối, cho bảng sang trang

    def enter_heading(self, depth: int, text: str) -> str:
        """Trả về đề mục bị thay thế mà chưa có nội dung (mục chỉ có hình), để không mất chữ."""
        dropped = ""
        if self.headings and self.headings[-1][0] >= depth:
            dropped = self.empty_heading
        self.headings = [item for item in self.headings if item[0] < depth] + [(depth, text)]
        self.empty_heading = text
        return dropped

    def context(self) -> str:
        self.empty_heading = ""
        titles = [self.chapter, *(text for _, text in self.headings)]
        return "\n".join(title for title in titles if title)


def _heading_depth(text: str) -> int | None:
    """Cấp đề mục đánh số; `1. Bước đầu` là bước liệt kê, chỉ cấp 1 viết hoa mới là đề mục."""
    match = HEADING.match(text)
    if match is None or "...." in text or len(text) > HEADING_MAX_CHARS:
        return None
    depth = match.group(1).count(".") + 1
    return None if depth == 1 and not text.isupper() else depth


def _texts(row: list[pymupdf.Rect | None], words: list[tuple]) -> Cells:
    cells = ((cell, cell_text(words, cell)) for cell in row if cell is not None)
    return [(cell, text) for cell, text in cells if text]


def _header_rows(rows: list[Cells]) -> int:
    """Hàng tiêu đề là các hàng đầu, tới hàng dữ liệu đầu tiên (bắt đầu bằng số)."""
    if max((len(row) for row in rows), default=0) < MATRIX_MIN_COLUMNS:
        return 0
    return next((i for i, row in enumerate(rows) if row[0][1][0].isdigit()), 0)


def _make_header(rows: list[Cells], x0: float) -> _Header:
    """Tên cột lấy từ hàng tiêu đề nhiều ô nhất, hàng trên được ưu tiên (km trước tháng)."""
    cells = max(rows, key=len)
    widths = sorted(cell.width for cell, _ in cells)
    limit = widths[len(widths) // 2] * TITLE_WIDTH_RATIO
    return _Header(
        lines=[" | ".join(text for _, text in row) for row in rows],
        columns=[(cell, text) for cell, text in cells if cell.width <= limit],
        x0=x0,
    )


def _in_column(cell: pymupdf.Rect, header: pymupdf.Rect) -> bool:
    """Xét hai chiều vì ô dữ liệu có thể rộng hơn hoặc hẹp hơn ô tiêu đề."""
    return cell.x0 <= center(header).x <= cell.x1 or header.x0 <= center(cell).x <= header.x1


def _is_section(text: str) -> bool:
    """`BÁNH XE` là tiêu đề nhóm; `48V 3500W`, `BLYYMMDDXXXX` là dữ liệu viết hoa."""
    return text.isupper() and " " in text and not any(c.isdigit() for c in text)


def _format_values(values: list[tuple[str, str]]) -> str:
    """(cột, giá trị) → chuỗi; giá trị lặp gộp lại: `KT: 1, 5, 10`."""
    groups: dict[str, list[str]] = {}
    for name, value in values:
        groups.setdefault(value, []).append(name)
    return "; ".join(
        f"{value}: {', '.join(names)}" if len(names) > 1 else f"{names[0]}: {value}"
        for value, names in groups.items()
    )


def _records(values: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    """Bảng xếp song song nhiều cặp cột (`Mã lỗi | Mô tả | Mã lỗi | Mô tả`): tách từng bản ghi."""
    names = [name for name, _ in values]
    if not names or names.count(names[0]) == 1:
        return [values]
    period = names.index(names[0], 1)
    return [values[i : i + period] for i in range(0, len(values), period)]


def _outside_cells(table: Table, words: list[tuple]) -> list[str]:
    """Chữ trong `words` (đã lọc theo khung bảng) nằm ngoài mọi ô: khung rộng hơn lưới ô thật."""
    cells = [cell for row in table.rows for cell in row if cell is not None]
    lines: dict[tuple[int, int], list[str]] = {}
    for word in words:
        point = center(pymupdf.Rect(word[:4]))
        if not any(cell.contains(point) for cell in cells):
            lines.setdefault((word[5], word[6]), []).append(word[4])
    return [" ".join(line) for line in lines.values()]


def _table_blocks(
    table: Table, words: list[tuple], previous: _Header | None, state: _State, caption: str = ""
) -> tuple[list[TextBlock], _Header | None]:
    """Mỗi nhóm của bảng một khối để nhóm không loãng vì nhóm khác cùng bảng.

    Bảng không có tiêu đề riêng dùng `previous` (bảng sang trang). Trả kèm tiêu đề của bảng.
    """
    words = [word for word in words if table.bbox.contains(center(pymupdf.Rect(word[:4])))]
    rows = [row for row in (_texts(row, words) for row in table.rows) if row]
    count = _header_rows(rows)
    header = _make_header(rows[:count], table.bbox.x0) if count else None
    continues = header is None and previous and rows and rows[0][0][1][0].isdigit()
    if continues and abs(previous.x0 - table.bbox.x0) <= SAME_TABLE_X_PT:
        header = previous
    columns = header.columns if header else []
    header_lines = header.lines if header else []

    def start_group(title: str = "") -> tuple[str, str, list[str]]:
        return state.context(), title, []

    groups = [start_group()]
    labels: Cells = []
    for row in rows[count:]:
        title = row[0][1] if len(row) == 1 else ""
        depth = _heading_depth(title)
        if depth is not None and (dropped := state.enter_heading(depth, title)):
            groups[-1][2].append(dropped)  # find_tables gộp cả đề mục sát bảng vào bảng
        if depth is not None or _is_section(title):
            groups.append(start_group("" if depth is not None else title))
            labels = []
            continue
        values, new_labels = [], []
        for cell, text in row:
            names = [n for rect, n in columns if _in_column(cell, rect)]
            if len(names) == 1:
                values.append((names[0], text))
            else:  # Không thuộc cột giá trị, hoặc ô gộp nhiều cột
                new_labels.append((cell, text))
        # Ô gộp nhiều hàng chỉ có chữ ở hàng đầu: hàng sau kế thừa nhãn nằm bên trái nó
        left_edge = new_labels[0][0].x0 if new_labels else float("inf")
        labels = [item for item in labels if item[0].x1 <= left_edge] + new_labels
        label = " | ".join(text for _, text in labels)
        for record in _records(values):
            line = ": ".join(part for part in (label, _format_values(record)) if part)
            groups[-1][2].append(line)
    groups[-1][2].extend(_outside_cells(table, words))

    blocks = [
        TextBlock(
            header="\n".join(p for p in (context, caption, *header_lines, title) if p),
            rows=lines or [title],  # Tiêu đề nhóm không có hàng nào vẫn là dữ liệu nguồn
        )
        for context, title, lines in groups
        if title or lines
    ]
    return blocks, header


def _line_key(word: tuple) -> tuple[int, int]:
    return word[5], word[6]


def _band_lines(page: pymupdf.Page, top: float, bottom: float) -> dict[tuple[int, int], str]:
    """Các dòng có chữ nằm trong dải sát mép trên hoặc dưới trang."""
    lines: dict[tuple[int, int], list[str]] = {}
    for word in page.get_text("words"):
        middle = center(pymupdf.Rect(word[:4])).y
        if middle < page.rect.y0 + top or middle > page.rect.y1 - bottom:
            lines.setdefault(_line_key(word), []).append(word[4])
    return {key: " ".join(words) for key, words in lines.items()}


def _pattern(line: str) -> str:
    """Bỏ số thứ tự ở cuối để `Mục lục.1`, `Mục lục.2` là cùng một dòng lặp.

    Chỉ bỏ số dính sau chữ hoặc dấu: `100.000 km`, `160.000 km` vẫn khác nhau, không bị coi là
    footer. Dòng chỉ có số (`12`, `1#`) là số trang, xử lý ở `_is_page_number`.
    """
    return re.sub(r"(?<=\D)\d+$", "", line).strip()


def _is_page_number(line: str) -> bool:
    return re.fullmatch(r"\d+\W?", line) is not None


def _repeated_margins(bands: list[dict[tuple[int, int], str]]) -> set[str]:
    """Header/footer là dòng lặp lại trên nhiều trang; dòng sát mép không lặp là nội dung."""
    counts = Counter(
        pattern
        for lines in bands
        for pattern in {_pattern(line) for line in lines.values()}
        if pattern
    )
    return {pattern for pattern, count in counts.items() if count >= MARGIN_REPEAT_PAGES}


def _chapter(layout: PageLayout, furniture: set[tuple[int, int]], top: float) -> str:
    """Tên chương ở dòng lặp phía trên: ngữ cảnh hữu ích cho retrieval; số trang thì không."""
    parts = [
        word[4]
        for word in layout.words
        if _line_key(word) in furniture
        and center(pymupdf.Rect(word[:4])).y < top
        and not word[4].isdigit()
    ]
    return " ".join(parts)


def _text_regions(
    layout: PageLayout, furniture: set[tuple[int, int]]
) -> list[tuple[float, list[str]]]:
    """(y đầu, các dòng) từng khối chữ ngoài header/footer và bảng, giữ thứ tự PDF."""
    tables = [table.bbox for table in layout.tables]
    regions: dict[int, tuple[float, dict[int, list[str]]]] = {}
    for word in layout.words:
        point = center(pymupdf.Rect(word[:4]))
        if _line_key(word) not in furniture and not any(area.contains(point) for area in tables):
            top, lines = regions.setdefault(word[5], (point.y, {}))
            regions[word[5]] = (min(top, point.y), lines)
            lines.setdefault(word[6], []).append(word[4])
    result = []
    for top, lines in regions.values():
        kept = [" ".join(line) for line in lines.values()]
        kept = [line for line in kept if not LABEL.match(line)]
        if kept:
            result.append((top, kept))
    return result


def _page_blocks(
    layout: PageLayout, regions: list[tuple[float, list[str]]], state: _State
) -> list[TextBlock]:
    """Đi theo thứ tự đọc, chèn bảng vào đúng chỗ để đề mục áp dụng đúng cho bảng."""
    blocks: list[TextBlock] = []
    paragraphs: list[str] = []

    def flush_text() -> None:
        if paragraphs:
            blocks.append(TextBlock(header=state.context(), rows=paragraphs.copy()))
            paragraphs.clear()

    tables = list(layout.tables)
    inherited = state.table_header
    state.table_header = None
    for top, lines in [*regions, (float("inf"), [])]:  # Dòng cuối để xả các bảng còn lại
        while tables and tables[0].bbox.y0 < top:
            caption = ""
            if paragraphs and len(paragraphs[-1]) <= CAPTION_MAX_CHARS:
                if not paragraphs[-1].endswith((".", ":", ";")):
                    caption = paragraphs.pop()
            flush_text()
            rendered, state.table_header = _table_blocks(
                tables.pop(0), layout.words, inherited, state, caption
            )
            blocks.extend(rendered)
            inherited = None
        paragraph: list[str] = []
        for line in lines:
            depth = _heading_depth(line)
            if depth is None:
                paragraph.append(line)
                continue
            if paragraph:
                paragraphs.append(" ".join(paragraph))
                paragraph = []
            flush_text()
            if dropped := state.enter_heading(depth, line):
                paragraphs.append(dropped)
        if paragraph:
            paragraphs.append(" ".join(paragraph))
    flush_text()
    return blocks


def _normalized(layout: PageLayout, number: int) -> tuple[PageLayout, list[str]]:
    """Chuẩn hóa chữ một lần tại biên: mọi khối dựng từ `words` nên đều đã NFC, không NUL."""
    if not layout.words:  # "".split("\n") trả một phần tử, không khớp số từ
        return layout, []
    text, warnings = normalize_text("\n".join(w[4] for w in layout.words), f"PDF page {number}")
    words = [(*w[:4], t, *w[5:]) for w, t in zip(layout.words, text.split("\n"), strict=True)]
    return replace(layout, words=words), warnings


class StructuredPDFParser:
    formats = ("pdf",)

    def __init__(self, margin_top_pt: float, margin_bottom_pt: float) -> None:
        self.margin_top_pt = margin_top_pt
        self.margin_bottom_pt = margin_bottom_pt

    def parse(self, path: Path, document: Document) -> ParsedDocument:
        try:
            pdf = pymupdf.open(path)
        except (pymupdf.FileDataError, OSError) as exc:
            raise IngestionError(f"Cannot parse PDF: {path.name}") from exc
        with pdf:
            if pdf.needs_pass and not pdf.authenticate(""):
                raise IngestionError("Password-protected PDFs are not supported")
            pages = []
            state = _State()
            top, bottom = self.margin_top_pt, self.margin_bottom_pt
            # Dải mép trang dùng cho cả đếm dòng lặp lẫn từng trang. analyze_page vẫn đọc chữ lại:
            # words của nó đã chuẩn hóa NFC, dùng chung sẽ làm khác mẫu so với lúc đếm.
            bands = [_band_lines(page, top, bottom) for page in pdf]
            repeated = _repeated_margins(bands)
            for number, page in enumerate(pdf, start=1):
                layout, warnings = _normalized(analyze_page(page), number)
                furniture = {
                    key
                    for key, line in bands[number - 1].items()
                    if _is_page_number(line) or _pattern(line) in repeated
                }
                chapter = _chapter(layout, furniture, page.rect.y0 + top)
                if chapter and chapter != state.chapter:
                    state.chapter, state.headings = chapter, []
                blocks = _page_blocks(layout, _text_regions(layout, furniture), state)
                # Trang chỉ có đề mục và hình: không có khối, đề mục đi cùng nội dung trang sau
                text = "\n".join(row for block in blocks for row in block.rows)
                pages.append(
                    PageText(
                        page=number,
                        page_label=page.get_label() or None,
                        text=text,
                        blocks=blocks,
                        warnings=warnings,
                    )
                )
        if not pages:
            raise IngestionError("PDF has no pages")
        return ParsedDocument(document=document, pages=pages)
