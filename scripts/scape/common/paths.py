"""Resolve the local artifact layout owned by the collectors."""

from pathlib import Path

from scripts.scape.common.catalog import SourceEntry
from src.domain.documents import Document
from src.ingestion.validate import SUPPORTED_SUFFIXES


def source_path(raw_dir: Path, document: Document | SourceEntry) -> Path:
    return artifact_path(
        raw_dir, document.doc_id, document.format, document.doc_type, document.version
    )


def artifact_path(
    raw_dir: Path, doc_id: str, file_format: str, doc_type: str, version: str | None = None
) -> Path:
    """Resolve collector paths and local inputs using the same artifact layout."""
    suffixes = SUPPORTED_SUFFIXES.get(file_format)
    if suffixes is None:
        raise ValueError("Week-1 manifest supports PDF and Markdown only")
    filename = f"{doc_id}{suffixes[0]}"
    if file_format == "pdf" and doc_type == "spec_sheet":
        return raw_dir / "brochures" / filename
    if file_format == "pdf" and doc_type == "manual":
        return raw_dir / "manuals" / "pdf" / filename
    if file_format == "markdown" and doc_type == "manual":
        return raw_dir / "manuals" / "html" / filename
    if file_format == "pdf" and doc_type == "warranty_policy":
        return raw_dir / "warranty" / filename
    if file_format == "markdown" and doc_type == "warranty_policy":
        return raw_dir.parent / "derived" / "warranty-policies" / filename
    if file_format == "pdf" and doc_type == "sales_policy":
        return raw_dir / "sale-policies" / filename
    return raw_dir / filename
