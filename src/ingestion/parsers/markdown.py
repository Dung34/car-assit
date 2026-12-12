"""Parse Markdown heading regions while retaining source text and H1 evidence IDs."""

from collections import Counter
from pathlib import Path

from markdown_it import MarkdownIt
from markdown_it.token import Token

from src.domain.documents import Document, PageText, ParsedDocument, section_slug
from src.ingestion.errors import IngestionError
from src.ingestion.normalize import normalize_text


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
        tokens = MarkdownIt("commonmark").parse("".join(lines))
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
