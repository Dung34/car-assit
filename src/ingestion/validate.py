"""Validate source bytes and parsed content before writing to storage."""

import unicodedata
from pathlib import Path

from src.core.files import checksum_file
from src.domain.documents import Document, ParsedDocument, SourceFormat
from src.ingestion.errors import IngestionError, UnsupportedFormatError

# Collectors use the first suffix as the canonical artifact extension.
SUPPORTED_SUFFIXES = {
    SourceFormat.PDF: (".pdf",),
    SourceFormat.MARKDOWN: (".md", ".markdown"),
    SourceFormat.HTML: (".html",),
}
FORMAT_BY_SUFFIX = {
    suffix: fmt.value for fmt, suffixes in SUPPORTED_SUFFIXES.items() for suffix in suffixes
}
UNSUPPORTED_FORMAT = f"Supported formats: {', '.join(SUPPORTED_SUFFIXES)}"


def validate_source(path: Path, document: Document) -> None:
    if document.format not in SUPPORTED_SUFFIXES:
        raise UnsupportedFormatError(UNSUPPORTED_FORMAT)
    if path.suffix.lower() not in SUPPORTED_SUFFIXES[document.format]:
        raise UnsupportedFormatError("File extension does not match document format")
    if not path.is_file() or path.stat().st_size == 0:
        raise IngestionError(f"Source is missing or empty: {path.name}")
    if not document.title.strip() or not document.source_uri.strip():
        raise IngestionError("Document title and source_uri must not be blank")
    for field, value in document.model_dump().items():
        if isinstance(value, str) and "\x00" in value:
            raise IngestionError(f"Document metadata field {field} contains NUL")
    if document.retrieved_at.utcoffset() is None:
        raise IngestionError("retrieved_at must include a timezone")
    if checksum_file(path) != document.checksum_sha256:
        raise IngestionError(f"Checksum mismatch for {document.doc_id}")


def validate_parsed(parsed: ParsedDocument) -> list[str]:
    warnings: list[str] = []
    section_roots: dict[str, str] = {}
    has_text = False
    for index, page in enumerate(parsed.pages, start=1):
        warnings.extend(page.warnings)
        if "\x00" in page.text or any("\x00" in heading for heading in page.section_path):
            raise IngestionError(f"Uncleaned NUL in source unit {index}")
        if not unicodedata.is_normalized("NFC", page.text):
            raise IngestionError("Parser output must use Unicode NFC")
        if parsed.document.format == SourceFormat.PDF:
            if page.page != index:
                raise IngestionError("PDF pages must retain physical 1-based numbering")
        else:
            if page.page is not None or not page.section_path or not page.section_path[0].strip():
                raise IngestionError("Markdown requires a section path and page=None")
            if page.section_id is not None:
                root = section_roots.setdefault(page.section_id, page.section_path[0])
                if root != page.section_path[0]:
                    raise IngestionError("A Markdown section_id cannot identify different H1 roots")
        if page.text.strip():
            has_text = True
        else:
            warnings.append(f"Empty source unit {index}; no chunks will be generated for it")
    if not has_text:
        if parsed.document.format == SourceFormat.PDF:
            raise IngestionError("No usable text; scanned PDF needs OCR (outside week-1 scope)")
        raise IngestionError("No usable text after Markdown normalization")
    return list(dict.fromkeys(warnings))
