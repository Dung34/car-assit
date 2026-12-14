"""Parse Markdown heading regions while retaining source text and H1 evidence IDs.

Mỗi vùng heading kèm `blocks` cho chunker `structured`: đoạn văn và mục danh sách là các dòng
của một khối, mỗi bảng là một khối riêng có header gồm đường dẫn heading, câu dẫn ngay trước
bảng và dòng tiêu đề bảng. Chunker lặp lại header ở mỗi chunk, nên không cắt bảng mất tiêu đề.
"""

from bisect import bisect_left
from collections import Counter
from pathlib import Path

from markdown_it import MarkdownIt
from markdown_it.token import Token

from src.domain.documents import Document, PageText, ParsedDocument, TextBlock, section_slug
from src.ingestion.errors import IngestionError
from src.ingestion.normalize import normalize_text

CAPTION_MAX_CHARS = 200  # Đoạn ngắn ngay trước bảng là câu dẫn, đưa vào header của bảng


def _title(tokens: list[Token]) -> str:
    parts: list[str] = []
    for token in tokens:
        if token.children:
            parts.append(_title(token.children))
        elif token.type in {"text", "code_inline"}:
            parts.append(token.content)
        elif token.type in {"softbreak", "hardbreak"}:
            parts.append(" ")
    return " ".join("".join(parts).split())


def _top_level(tokens: list[Token]) -> list[tuple[Token, list[tuple[int, int]]]]:
    """Khối cấp cao nhất kèm khoảng dòng: mỗi mục danh sách một khoảng, khối khác một khoảng."""
    blocks: list[tuple[Token, list[tuple[int, int]]]] = []
    for index, token in enumerate(tokens):
        if token.level != 0 or token.map is None or token.nesting == -1:
            continue
        spans = [(token.map[0], token.map[1])]
        if token.type in {"bullet_list_open", "ordered_list_open"}:
            items = []
            for item in tokens[index + 1 :]:
                if item.level == 0:
                    break
                if item.type == "list_item_open" and item.level == 1 and item.map is not None:
                    items.append((item.map[0], item.map[1]))
            spans = items or spans
        blocks.append((token, spans))
    return blocks


def _region_blocks(
    blocks: list[tuple[Token, list[tuple[int, int]]]], lines: list[str], header: str
) -> list[TextBlock]:
    """Các `TextBlock` từ khối cấp cao nhất của một vùng heading, giữ thứ tự nguồn."""

    def text(first: int, last: int, sep: str = " ") -> str:
        return sep.join(line.strip() for line in lines[first:last] if line.strip())

    result: list[TextBlock] = []
    rows: list[str] = []
    after_paragraph = False  # Dòng cuối của `rows` là một đoạn văn (ứng viên câu dẫn bảng)
    for token, spans in blocks:
        if token.type == "heading_open":
            continue
        if token.type != "table_open":
            sep = "\n" if token.type in {"fence", "code_block", "html_block"} else " "
            new_rows = [row for first, last in spans if (row := text(first, last, sep))]
            rows.extend(new_rows)
            after_paragraph = bool(new_rows) and token.type == "paragraph_open"
            continue
        table = [line.strip() for line in lines[token.map[0] : token.map[1]] if line.strip()]
        if len(table) <= 2:  # Chỉ có tiêu đề bảng: không có dòng để lặp header, giữ như văn bản
            rows.extend(table)
            after_paragraph = False
            continue
        caption = []
        if after_paragraph and len(rows[-1]) <= CAPTION_MAX_CHARS:
            caption = [rows.pop()]
        after_paragraph = False
        if rows:
            result.append(TextBlock(header=header, rows=rows))
            rows = []
        result.append(TextBlock(header="\n".join([header, *caption, *table[:2]]), rows=table[2:]))
    if rows:
        result.append(TextBlock(header=header, rows=rows))
    return result


class MarkdownParser:
    formats = ("markdown",)

    def parse(self, path: Path, document: Document) -> ParsedDocument:
        try:
            source_lines = path.read_text(encoding="utf-8-sig").splitlines(keepends=True)
        except (UnicodeError, OSError) as exc:
            raise IngestionError(f"Cannot read Markdown as UTF-8: {path.name}") from exc
        lines: list[str] = []
        line_warnings: list[list[str]] = []
        for number, line in enumerate(source_lines, start=1):
            normalized, warnings = normalize_text(line, f"Markdown line {number}")
            lines.append(normalized)
            line_warnings.append(warnings)
        tokens = MarkdownIt("commonmark").enable("table").parse("".join(lines))
        top_level = _top_level(tokens)
        block_starts = [token.map[0] for token, _ in top_level]  # Tăng dần theo dòng nguồn
        headings = [
            (token.map[0], int(token.tag[1:]), _title(tokens[index + 1].children or []))
            for index, token in enumerate(tokens)
            if token.type == "heading_open" and token.level == 0 and token.map is not None
        ]
        pages: list[PageText] = []
        stack: list[tuple[int, str]] = []
        counts: Counter[str] = Counter()
        section_id = "~intro"
        start = 0
        path_names = ["Phần mở đầu"]

        def flush(end: int) -> None:
            content = "".join(lines[start:end]).strip()
            warnings = [warning for group in line_warnings[start:end] for warning in group]
            if content or warnings:
                pages.append(
                    PageText(
                        section_path=list(path_names),
                        section_id=section_id,
                        text=content,
                        warnings=warnings,
                        blocks=_region_blocks(
                            top_level[
                                bisect_left(block_starts, start) : bisect_left(block_starts, end)
                            ],
                            lines,
                            "\n".join(path_names),
                        ),
                    )
                )

        for line, level, heading_title in headings:
            flush(line)
            title = heading_title or "(Không có tiêu đề)"
            if level == 1:
                slug = section_slug(heading_title)
                counts[slug] += 1
                if slug:
                    section_id = slug if counts[slug] == 1 else f"{slug}~{counts[slug]}"
                else:
                    section_id = f"~section-{counts[slug]}"
                stack = [(1, title)]
            else:
                while stack and stack[-1][0] >= level:
                    stack.pop()
                if not stack:
                    stack = [(1, "Phần mở đầu")]
                stack.append((level, title))
            path_names = [name for _, name in stack]
            start = line
        flush(len(lines))
        if not pages:
            raise IngestionError("Markdown has no usable text")
        return ParsedDocument(document=document, pages=pages)
