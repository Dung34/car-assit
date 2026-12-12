"""Ingestion service shared by CLI and API; indexing is a separate post-commit step."""

from dataclasses import dataclass, field
from pathlib import Path

from src.domain.documents import Chunk, Document, WriteStatus
from src.domain.ports import Chunker, DocumentStore, Parser
from src.ingestion.errors import IngestionError, UnsupportedFormatError
from src.ingestion.parsers.markdown import MarkdownParser
from src.ingestion.parsers.pdf import PDFParser
from src.ingestion.validate import validate_parsed, validate_source


@dataclass(frozen=True)
class IngestionResult:
    document: Document
    chunks: list[Chunk]
    num_pages: int
    status: WriteStatus
    warnings: list[str] = field(default_factory=list)
    metadata_updated: bool = False


class IngestionPipeline:
    def __init__(
        self, store: DocumentStore, chunker: Chunker, parsers: tuple[Parser, ...] | None = None
    ) -> None:
        self.store = store
        self.chunker = chunker
        self.parsers = parsers if parsers is not None else (PDFParser(), MarkdownParser())

    def ingest(
        self, path: Path, document: Document, *, update_metadata: bool = False
    ) -> IngestionResult:
        validate_source(path, document)
        parser = next((p for p in self.parsers if document.format in p.formats), None)
        if parser is None:
            raise UnsupportedFormatError(f"No parser for {document.format}")
        parsed = parser.parse(path, document)
        warnings = validate_parsed(parsed)
        if document.format == "markdown" and any(p.section_id == "~intro" for p in parsed.pages):
            warnings.append(
                "Markdown text before an H1 uses the separate introductory evidence unit ~intro"
            )
        chunks = self.chunker.chunk(parsed)
        if not chunks:
            raise IngestionError("No non-empty chunks produced")
        written = self.store.write(document, chunks, update_metadata=update_metadata)
        return IngestionResult(
            document=written.document,
            chunks=written.chunks,
            num_pages=len(parsed.pages),
            status=written.status,
            warnings=warnings,
            metadata_updated=written.metadata_updated,
        )
