"""Ingestion service shared by CLI and API; indexing is a separate post-commit step."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from src.core.privacy import mask_counted
from src.domain.documents import Chunk, Document, PageText, WriteStatus
from src.domain.figures import Figure, Icon
from src.domain.pipeline import PipelineRun, PipelineStep
from src.domain.ports import Chunker, DocumentStore, Indexer, Parser
from src.ingestion.errors import IngestionError, UnsupportedFormatError
from src.ingestion.figures.pdf import FigureProcessor
from src.ingestion.ocr.reviewed import ReviewedPDFParser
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


def _mask_page(page: PageText, counts: Counter[str]) -> PageText:
    """Chỉ đếm trên `text`; `blocks` và `section_path` lặp lại nội dung đó nên không đếm lại."""
    repeated: Counter[str] = Counter()
    blocks = [
        block.model_copy(
            update={
                "header": mask_counted(block.header, repeated),
                "rows": [mask_counted(row, repeated) for row in block.rows],
            }
        )
        for block in page.blocks
    ]
    return page.model_copy(
        update={
            "text": mask_counted(page.text, counts),
            "section_path": [mask_counted(heading, repeated) for heading in page.section_path],
            "blocks": blocks,
        }
    )


def _mask_figure(figure: Figure, counts: Counter[str]) -> Figure:
    """Chỉ mask trường chữ; ID, hash, đường dẫn giữ nguyên vì mẫu số có thể khớp nhầm."""
    description = figure.description
    return figure.model_copy(
        update={
            "callouts": [
                c.model_copy(update={"text": mask_counted(c.text, counts)}) for c in figure.callouts
            ],
            "description": description.model_copy(
                update={
                    "description_vi": mask_counted(description.description_vi, counts),
                    "text_in_image": mask_counted(description.text_in_image, counts),
                    "callout_positions": [
                        p.model_copy(update={"position_vi": mask_counted(p.position_vi, counts)})
                        for p in description.callout_positions
                    ],
                }
            ),
        }
    )


def _mask_icon(icon: Icon, counts: Counter[str]) -> Icon:
    return icon.model_copy(
        update={
            "name_vi": mask_counted(icon.name_vi, counts),
            "description_vi": mask_counted(icon.description_vi, counts),
        }
    )


Progress = Callable[[PipelineRun], None]


@contextmanager
def _stage(run: PipelineRun, name: str, progress: Progress | None) -> Iterator[PipelineStep]:
    """Ghi một bước vào run: thời gian, stats, lỗi. Bước lỗi thì các bước sau không chạy.

    `progress` (worker) được gọi khi bước bắt đầu và kết thúc để UI xem tiến độ.
    """
    step = PipelineStep(stage=name, status="running", started_at=datetime.now(UTC))
    run.steps.append(step)
    if progress:
        progress(run)
    try:
        yield step
    except Exception as exc:
        step.status, step.error = "failed", str(exc)[:500]
        raise
    finally:
        step.finished_at = datetime.now(UTC)
    if step.status == "running":
        step.status = "succeeded"
    if progress:
        progress(run)


class IngestionPipeline:
    def __init__(
        self,
        store: DocumentStore,
        chunker: Chunker,
        parsers: tuple[Parser, ...] | None = None,
        figures: FigureProcessor | None = None,
        indexer: Indexer | None = None,
    ) -> None:
        self.store = store
        self.chunker = chunker
        self.parsers = parsers if parsers is not None else (PDFParser(), MarkdownParser())
        self.figures = figures
        self.indexer = indexer

    def ingest(
        self,
        path: Path,
        document: Document,
        *,
        update_metadata: bool = False,
        run: PipelineRun | None = None,
        embed: bool = False,
        progress: Progress | None = None,
    ) -> IngestionResult:
        """Hình và chú giải được lưu để trích dẫn theo số; hình có chú giải được một chunk
        `figure_caption` (chữ nguồn, không qua VLM).

        `run` ghi lại từng bước (thời gian, stats, lỗi) trong bộ nhớ, mặc định trigger cli.
        `embed=True` thêm bước embed chunk (cần `indexer`); tắt thì bước được ghi `skipped`.
        """
        run = run or PipelineRun(doc_id=document.doc_id, trigger="cli")
        run.started_at = datetime.now(UTC)
        run.config = run.config | {
            "chunk_config_hash": self.chunker.config_hash(),
            "embed": embed,
        }
        try:
            result = self._ingest(path, document, run, update_metadata, progress)
            with _stage(run, "embed", progress) as step:
                if not embed:
                    step.status = "skipped"
                elif self.indexer is None:
                    raise IngestionError("Bật embed nhưng pipeline không có indexer")
                else:
                    step.stats = self.indexer.index(result.chunks)
        except Exception as exc:
            run.status, run.error, run.finished_at = "failed", str(exc)[:500], datetime.now(UTC)
            raise
        run.status, run.finished_at = "succeeded", datetime.now(UTC)
        return result

    def _ingest(
        self,
        path: Path,
        document: Document,
        run: PipelineRun,
        update_metadata: bool,
        progress: Progress | None,
    ) -> IngestionResult:
        with _stage(run, "validate", progress) as step:
            validate_source(path, document)
            step.stats = {"bytes": path.stat().st_size, "checksum_sha256": document.checksum_sha256}
        with _stage(run, "parse", progress) as step:
            parser = next((p for p in self.parsers if document.format in p.formats), None)
            if parser is None:
                raise UnsupportedFormatError(f"No parser for {document.format}")
            parsed = (
                parser.parse(path, document, source_validated=True)
                if isinstance(parser, ReviewedPDFParser)
                else parser.parse(path, document)
            )
            # Mask trước khi chunk: số bị cắt ở ranh giới chunk sẽ lọt nếu mask từng chunk
            counts: Counter[str] = Counter()
            parsed = parsed.model_copy(
                update={"pages": [_mask_page(p, counts) for p in parsed.pages]}
            )
            warnings = validate_parsed(parsed)
            if document.format == "markdown" and any(
                p.section_id == "~intro" for p in parsed.pages
            ):
                warnings.append(
                    "Markdown text before an H1 uses the separate introductory evidence unit ~intro"
                )
            step.stats = {
                "parser": type(parser).__name__,
                "pages": len(parsed.pages),
                "warnings": len(warnings),
                "processing_revision": parsed.processing_revision,
            }
        with _stage(run, "chunk", progress) as step:
            chunks = self.chunker.chunk(parsed)
            if not chunks:
                raise IngestionError("No non-empty chunks produced")
            step.stats = {"chunks": len(chunks), "chunk_config_hash": self.chunker.config_hash()}
        with _stage(run, "figures", progress) as step:
            figures, figure_chunks, icons = (
                self.figures.process(
                    path,
                    document,
                    config_hash=self.chunker.config_hash(),
                    start_seq=len(chunks),
                    parsed=parsed,
                    **({"source_validated": True} if parsed.processing_revision else {}),
                )
                if self.figures
                else ([], [], [])
            )
            if self.figures is None:
                step.status = "skipped"
            # Chữ trong hình/bảng icon không đi qua parser nên mask riêng
            figures = [_mask_figure(f, counts) for f in figures]
            figure_chunks = [
                c.model_copy(update={"text": mask_counted(c.text, counts)}) for c in figure_chunks
            ]
            icons = [_mask_icon(i, counts) for i in icons]
            step.stats = {
                "figures": len(figures),
                "figure_chunks": len(figure_chunks),
                "icons": len(icons),
            }
        if counts:
            summary = ", ".join(f"{label}={n}" for label, n in sorted(counts.items()))
            warnings.append(f"Masked PII: {summary}")
        with _stage(run, "store", progress) as step:
            written = self.store.write(
                document,
                chunks + figure_chunks,
                figures=figures,
                icons=icons,
                update_metadata=update_metadata,
            )
            step.stats = {
                "write_status": written.status,
                "set_key": written.chunks[0].set_key,
                "chunks": len(written.chunks),
                "masked_pii": dict(counts),
            }
            if written.status in ("duplicate", "metadata_updated"):
                step.status = "reused"
        return IngestionResult(
            document=written.document,
            chunks=written.chunks,
            num_pages=len(parsed.pages),
            status=written.status,
            warnings=warnings,
            metadata_updated=written.metadata_updated,
        )
