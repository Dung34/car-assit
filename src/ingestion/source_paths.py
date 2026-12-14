"""Đường dẫn file nguồn trong raw/ và đầu vào đã chuyển đổi trong processed/ (collector, worker
và script dùng chung)."""

import re
from pathlib import Path
from urllib.parse import urlsplit

from src.domain.documents import Document
from src.ingestion.validate import SUPPORTED_SUFFIXES, UNSUPPORTED_FORMAT


def page_slug(url: str) -> str:
    """Kiểm tra URL thuộc site và trả slug trang."""
    parts = urlsplit(url)
    slug = parts.path.strip("/")
    if (
        parts.scheme != "https"
        or parts.hostname != "vinfastvn.vn"
        or parts.username is not None
        or parts.password is not None
        or not re.fullmatch(r"[a-z0-9-]+", slug)
    ):
        raise ValueError(f"URL không phải trang xe của https://vinfastvn.vn: {url}")
    return slug


def source_path(raw_dir: Path, document: Document) -> Path:
    """`document`: Document hoặc mục manifest có cùng các trường (doc_id, format, doc_type…)."""
    if document.format == "markdown" and document.doc_type == "vehicle_profile":
        # Trang đại lý lưu theo slug URL như scraper, không theo doc_id (docs/DATA.md)
        slug = page_slug(document.source_uri)
        return raw_dir.parent / "processed/vinfastvn" / slug / "sections.md"
    return artifact_path(
        raw_dir, document.doc_id, document.format, document.doc_type, document.version
    )


def artifact_path(
    raw_dir: Path, doc_id: str, file_format: str, doc_type: str, version: str | None = None
) -> Path:
    """Resolve collector paths and local inputs using the same artifact layout."""
    suffixes = SUPPORTED_SUFFIXES.get(file_format)
    if suffixes is None:
        raise ValueError(UNSUPPORTED_FORMAT)
    filename = f"{doc_id}{suffixes[0]}"
    if file_format == "pdf" and doc_type == "spec_sheet":
        return raw_dir / "brochures" / filename
    if file_format == "pdf" and doc_type == "manual":
        return raw_dir / "manuals" / "pdf" / filename
    if file_format in {"markdown", "html"} and doc_type == "manual":
        kind = "markdown" if file_format == "markdown" else "html"
        return raw_dir.parent / "processed" / "manuals" / kind / filename
    if file_format == "pdf" and doc_type == "warranty_policy":
        return raw_dir / "warranty" / filename
    if file_format == "pdf" and doc_type == "sales_policy":
        return raw_dir / "sale-policies" / filename
    if file_format == "pdf" and doc_type == "fee_regulation":
        return raw_dir / "fees" / filename
    return raw_dir / filename
