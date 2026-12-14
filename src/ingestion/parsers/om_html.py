"""HTML sách hướng dẫn từ om.vinfastauto.com, đã gộp bởi `scripts.fetch_om`.

Mỗi `<article>` là một mục của sách, thành một `PageText` có `section_id` riêng. Class của site
cho biết đề mục, cảnh báo, bảng nên không phải suy từ bố cục như PDF.
"""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

from src.domain.documents import Document, PageText, ParsedDocument, TextBlock
from src.domain.figures import ICON_ID, ICON_TOKEN
from src.ingestion.errors import IngestionError
from src.ingestion.normalize import normalize_text

HEADING_LEVELS = {"Detail-Heading": 1, "Sub-Section": 2, "Sub-Sub-Heading": 3}
CALLOUT_SECTIONS = {"warning-part", "caution-part"}
ICON = "[biểu tượng]"  # Ảnh xen trong câu không có id; ảnh đứng riêng thì bỏ


def icon_token(image_id: str) -> str:
    """Ảnh có id (= tên file ảnh, vd. item14543_14600) giữ vị trí để hiện lại khi trả lời."""
    return f"[biểu tượng:{image_id}]" if ICON_ID.fullmatch(image_id) else ICON


class _Article(HTMLParser):
    """Dựng `TextBlock` của một mục: đề mục làm header, bảng và cảnh báo thành khối riêng."""

    def __init__(self, title: str, location: str) -> None:
        super().__init__(convert_charrefs=True)
        self.title = title
        self.location = location
        self.blocks: list[TextBlock] = []
        self.warnings: list[str] = []
        self.buffer: list[str] = []
        self.rows: list[str] = []
        self.headings: list[tuple[int, str]] = []
        self.empty_heading = ""  # Đề mục chưa có nội dung, không để mất khi bị thay thế
        self.heading_level: int | None = None
        self.image_paragraph = False
        self.cells: list[str] | None = None
        self.in_cell = False
        self.lists: list[int | None] = []  # None: gạch đầu dòng, số: thứ tự kế tiếp
        self.in_item = False
        self.section_depth = 0
        self.callout_depth: int | None = None

    def _header(self) -> str:
        return "\n".join([self.title, *(text for _, text in self.headings)])

    def _flush(self) -> None:
        if self.rows:
            self.empty_heading = ""
            self.blocks.append(TextBlock(header=self._header(), rows=self.rows))
            self.rows = []

    def _take(self) -> str:
        text = " ".join("".join(self.buffer).split())
        self.buffer = []
        return "" if ICON_TOKEN.fullmatch(text) else text

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        classes = (values.get("class") or "").split()
        if tag == "section":
            self.section_depth += 1
            if CALLOUT_SECTIONS & set(classes) and self.callout_depth is None:
                self._flush()
                self.callout_depth = self.section_depth
        elif tag == "p" and not self.in_cell and not self.in_item:
            self.heading_level = next(
                (HEADING_LEVELS[c] for c in classes if c in HEADING_LEVELS), None
            )
            self.image_paragraph = "Image" in classes
        elif tag == "table":
            self._flush()
        elif tag == "tr":
            self.cells = []
        elif tag in ("td", "th"):
            self.in_cell = True
        elif tag == "ul":
            self.lists.append(None)
        elif tag == "ol":
            self.lists.append(int(values.get("start") or 1))
        elif tag == "li":
            self.in_item = True
        elif tag == "br":
            self.buffer.append(" ")
        elif tag == "img" and not self.image_paragraph:
            self.buffer.append(f" {icon_token(values.get('id') or '')} ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "section":
            if self.callout_depth == self.section_depth:
                self._close_paragraph()
                self._flush()
                self.callout_depth = None
            self.section_depth -= 1
        elif tag == "p" and not self.in_cell and not self.in_item:
            self._close_paragraph()
        elif tag in ("td", "th"):
            self.in_cell = False
            if self.cells is not None and (cell := self._take()):
                self.cells.append(cell)
        elif tag == "tr":
            if self.cells:
                self.rows.append(" | ".join(self.cells))
            self.cells = None
        elif tag == "table":
            self._flush()
        elif tag in ("ul", "ol"):
            self.lists.pop()
        elif tag == "li":
            self.in_item = False
            if text := self._take():
                number = self.lists[-1] if self.lists else None
                self.rows.append(f"{number}. {text}" if number is not None else f"- {text}")
                if number is not None:
                    self.lists[-1] = number + 1

    def _close_paragraph(self) -> None:
        text = self._take()
        level, self.heading_level = self.heading_level, None
        self.image_paragraph = False
        if not text:
            return
        if level is None:
            self.rows.append(text)
            return
        self._flush()
        if self.empty_heading and self.headings and self.headings[-1][0] >= level:
            self.rows.append(self.empty_heading)
            self._flush()  # Ghi dưới đề mục của chính nó, trước khi bị thay
        self.headings = [item for item in self.headings if item[0] < level] + [(level, text)]
        self.empty_heading = text

    def handle_data(self, data: str) -> None:
        text, warnings = normalize_text(data, self.location)
        self.warnings.extend(warnings)
        self.buffer.append(text)

    def finish(self) -> None:
        self._close_paragraph()
        if self.empty_heading:
            self.rows.append(self.empty_heading)
        self._flush()


class _Bundle(HTMLParser):
    """Tách các `<article>` của file gộp, giữ nguyên HTML bên trong."""

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.text = text
        # getpos() chỉ đếm "\n"; splitlines() còn tách ở U+2028, \x0c... làm lệch vị trí cắt
        self.lines = [0]
        for line in text.split("\n"):
            self.lines.append(self.lines[-1] + len(line) + 1)
        self.articles: list[tuple[dict[str, str | None], str]] = []
        self.current: dict[str, str | None] | None = None
        self.start = 0

    def _offset(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "article":
            self.current = dict(attrs)
            self.start = self._offset() + len(self.get_starttag_text() or "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "article" and self.current is not None:
            self.articles.append((self.current, self.text[self.start : self._offset()]))
            self.current = None


class OmHtmlParser:
    formats = ("html",)

    def parse(self, path: Path, document: Document) -> ParsedDocument:
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeError, OSError) as exc:
            raise IngestionError(f"Cannot read HTML as UTF-8: {path.name}") from exc
        bundle = _Bundle(text)
        bundle.feed(text)
        if not bundle.articles:
            raise IngestionError(f"No <article> sections in {path.name}; run scripts.fetch_om")
        pages = []
        for attrs, body in bundle.articles:
            chapter, title = (
                normalize_text(attrs.get(name) or "", "HTML title")[0]
                for name in ("data-chapter", "data-title")
            )
            article_id = attrs.get("data-id")
            article = _Article(title, f"HTML section {article_id}")  # title vào header
            article.feed(body)
            article.close()
            article.finish()
            rows = [row for block in article.blocks for row in block.rows]
            pages.append(
                PageText(
                    section_path=[chapter, title],
                    section_id=f"om-{article_id}",
                    text="\n".join(rows),
                    blocks=article.blocks,
                    warnings=article.warnings,
                )
            )
        return ParsedDocument(document=document, pages=pages)
