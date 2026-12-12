"""Collect all HTML manual sections into one Markdown file per model/year."""

import gzip
import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

from src.ingestion.validate import checksum_file

from . import api
from .storage import atomic_bytes, atomic_json, document_id, manual_path, migrate_artifact, now


def _walk(nodes: object, parents: tuple[str, ...] = ()):
    if not isinstance(nodes, list):
        return
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("Invalid menu node")
        name = " ".join(str(node.get("name") or "").split()) or f"Mục {node.get('id')}"
        path = (*parents, name)
        children = node.get("childs") or []
        if not isinstance(children, list) or not isinstance(node.get("level", 0), int):
            raise ValueError("Invalid menu structure")
        if node.get("id") is not None and (
            node.get("level", 0) >= 2
            or any(
                node.get(field)
                for field in ("html", "html_web", "html_capp", "html_mhu", "href", "html_deferred")
            )
            or not children
        ):
            yield node, path
        yield from _walk(children, path)


def _find_node(payload: dict, section_id: str) -> dict | None:
    for node, _ in _walk(payload.get("data")):
        if str(node.get("id")) == section_id:
            return node
    return None


def _html(node: dict) -> str:
    return next(
        (
            value
            for field in ("html", "html_web", "html_capp", "html_mhu")
            if isinstance(value := node.get(field), str) and value.strip()
        ),
        "",
    )


def _content(node: dict) -> bool:
    return bool(_html(node) or node.get("href"))


class HtmlToMarkdown(HTMLParser):
    """Keep readable text, list/table structure and image/link references."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.list_depth = 0
        self.link_stack: list[str | None] = []
        self.table_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = dict(attrs)
        if tag in {"script", "style"}:
            self.skip += 1
            return
        if self.skip:
            return
        if tag in {"p", "div", "section", "article", "blockquote"}:
            self.parts.append("\n\n")
            if tag == "p" and "Detail-Heading" in (attrs_dict.get("class") or ""):
                self.parts.append("## ")
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append("\n\n" + "#" * min(int(tag[1]) + 1, 6) + " ")
        elif tag == "br":
            self.parts.append("\n")
        elif tag in {"ul", "ol"}:
            self.list_depth += 1
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n" + "  " * max(self.list_depth - 1, 0) + "- ")
        elif tag == "table":
            self.table_depth += 1
            self.parts.append("\n\n")
        elif tag == "tr":
            self.parts.append("\n| ")
        elif tag in {"td", "th"}:
            if self.parts and not self.parts[-1].endswith("| "):
                self.parts.append(" | ")
        elif tag == "img":
            src = attrs_dict.get("src") or ""
            alt = attrs_dict.get("alt") or "Hình minh họa"
            if src:
                self.parts.append(f" ![{alt}]({urljoin('https://om.vinfastauto.com/', src)}) ")
        elif tag == "a":
            self.link_stack.append(attrs_dict.get("href"))

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in {"p", "div", "section", "article", "blockquote", "table"}:
            self.parts.append("\n\n")
        elif tag in {"ul", "ol"}:
            self.list_depth = max(0, self.list_depth - 1)
            self.parts.append("\n")
        elif tag == "tr":
            self.parts.append(" |\n")
        elif tag == "a" and self.link_stack:
            href = self.link_stack.pop()
            if href and not href.startswith("#"):
                self.parts.append(f" ({urljoin('https://om.vinfastauto.com/', href)})")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data.replace("\xa0", " "))

    def render(self) -> str:
        value = "".join(self.parts)
        value = re.sub(r"[ \t]+", " ", value)
        value = re.sub(r" *\n *", "\n", value)
        value = re.sub(r"\n{3,}", "\n\n", value)
        return value.strip()


def collect(
    item: dict,
    data_dir: Path,
    limiter: api.RateLimiter,
    refresh: bool,
    previous: dict | None = None,
) -> dict:
    model = item["model_name"]
    year = int(item["year"])
    key = document_id(item)
    raw_path = data_dir / "processed/manuals/cache" / key
    sections_path = raw_path / "sections"
    output_path = manual_path(data_dir, item)
    menu_url = api.menu_url(model, year)
    result = {
        "model_name": model,
        "model_code": item.get("model_code"),
        "category": item.get("category"),
        "model_year": year,
        "menu_api_url": menu_url,
        "doc_id": key,
        "source_uri": menu_url,
        "format": "markdown",
        "cache_dir": str(raw_path.relative_to(data_dir)),
        "markdown_path": str(output_path.relative_to(data_dir)),
        "status": "incomplete",
    }
    try:
        expected = previous.get("checksum_sha256") if previous else None
        migrate_artifact(data_dir / "derived/manuals" / f"{key}.md", output_path, expected)
        if output_path.is_file() and expected and checksum_file(output_path) != expected:
            raise ValueError("Local Markdown checksum differs from manifest")
        old_cache = data_dir / "raw/manuals-html" / key
        if old_cache.is_dir() and not raw_path.exists():
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            old_cache.replace(raw_path)
        menu = api.request_json(menu_url, limiter)
        atomic_json(
            raw_path / "menu.json",
            {"source_url": menu_url, "retrieved_at": now(), "response": menu},
        )
        if menu.get("pdf"):
            raise ValueError("API now provides a PDF; re-run PDF discovery")
        sections = [(node, path) for node, path in _walk(menu.get("data"))]
        if not sections:
            raise ValueError("Menu has no sections")
        if len({str(node["id"]) for node, _ in sections}) != len(sections):
            raise ValueError("Duplicate chapter IDs in menu")
        result["sections_expected"] = len(sections)
        completed: list[tuple[dict, tuple[str, ...], str]] = []
        empty_sections = []
        errors = []
        for menu_node, path in sections:
            section_id = str(menu_node["id"])
            if not re.fullmatch(r"[A-Za-z0-9_-]+", section_id):
                raise ValueError("Invalid chapter ID in menu")
            section_url = api.menu_url(model, year, section_id)
            if (
                not _content(menu_node)
                and not menu_node.get("html_deferred")
                and not menu_node.get("content_revision")
            ):
                empty_sections.append({"section_id": section_id, "section_path": list(path)})
                completed.append((menu_node, path, menu_url))
                continue
            cache = sections_path / f"{section_id}.json.gz"
            current_revision = menu_node.get("content_revision")
            cached = None
            if cache.is_file() and not refresh and current_revision:
                try:
                    with gzip.open(cache, "rt", encoding="utf-8") as saved:
                        cached = json.load(saved)
                    if (
                        not isinstance(cached, dict)
                        or cached.get("content_revision") != current_revision
                        or not _content(_find_node(cached["response"], section_id) or {})
                    ):
                        cached = None
                except (OSError, ValueError, KeyError, TypeError):
                    cached = None
            try:
                if cached is not None:
                    node = _find_node(cached["response"], section_id)
                elif _content(menu_node) and not menu_node.get("html_deferred"):
                    node = menu_node
                    atomic_json(
                        cache,
                        {
                            "source_url": menu_url,
                            "retrieved_at": now(),
                            "content_revision": current_revision,
                            "response": menu,
                        },
                        compress=True,
                    )
                else:
                    response = api.request_json(section_url, limiter)
                    node = _find_node(response, section_id)
                    if (
                        str(response.get("chapter_id")) != section_id
                        or not node
                        or not _content(node)
                    ):
                        raise ValueError("Response does not contain the requested section content")
                    atomic_json(
                        cache,
                        {
                            "source_url": section_url,
                            "retrieved_at": now(),
                            "content_revision": current_revision,
                            "response": response,
                        },
                        compress=True,
                    )
                if not node or not _content(node):
                    raise ValueError("Section has no HTML or link")
                completed.append((node, path, section_url))
            except (OSError, ValueError) as exc:
                errors.append(
                    {"section_id": section_id, "section_path": list(path), "error": str(exc)[:300]}
                )
        result["sections_collected"] = len(completed) - len(empty_sections)
        result["sections_accounted_for"] = len(completed)
        result["empty_sections"] = empty_sections
        result["missing_sections"] = errors
        if errors:
            return result

        result["linked_sections"] = [
            str(node["id"]) for node, _, _ in completed if node.get("href") and not _html(node)
        ]
        result["image_sections"] = [
            str(node["id"]) for node, _, _ in completed if "<img" in _html(node).lower()
        ]
        parts = []
        for node, path, section_url in completed:
            raw_html = _html(node)
            converter = HtmlToMarkdown()
            converter.feed(raw_html)
            body = converter.render()
            if not body and node.get("href"):
                target = urljoin("https://om.vinfastauto.com/", node["href"])
                body = f"[Mở tài liệu liên kết]({target})"
            if not body:
                body = "Mục này có trong mục lục nhưng API VinFast không cung cấp nội dung."
            heading = " / ".join(path).replace("\n", " ")
            parts.append(f"# {heading}\n\nNguồn: {section_url}\n\n{body}\n")
        markdown = "\n".join(parts).encode("utf-8")
        checksum = hashlib.sha256(markdown).hexdigest()
        if expected and checksum != expected:
            raise ValueError("Manual content changed; register a new document version")
        if not output_path.is_file() or checksum_file(output_path) != checksum:
            atomic_bytes(output_path, markdown)
        result.update(
            status="complete",
            checksum_sha256=checksum,
            retrieved_at=previous["retrieved_at"] if previous else now(),
            bytes=len(markdown),
        )
        return result
    except (OSError, ValueError) as exc:
        result["status"] = "error"
        result["error"] = str(exc)[:500]
        return result
