"""Dựng chunker và pipeline ingest từ config; dùng chung cho scripts và src/api/real.py."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.core.config import IngestionConfig, Settings, load_ingestion_config
from src.domain.ports import DocumentStore, Indexer
from src.ingestion.brochure.parser import BrochureVLMParser
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.chunkers.structured import StructuredChunker
from src.ingestion.figures.pdf import PROCESSING_VERSION, FigureProcessor
from src.ingestion.ocr.figure_assets import CROP_PLAN, OCRFigureProcessor
from src.ingestion.ocr.reviewed import REVIEW_LOCK, ReviewedOCRCatalog, ReviewedPDFParser
from src.ingestion.parsers.markdown import MarkdownParser
from src.ingestion.parsers.om_html import OmHtmlParser
from src.ingestion.parsers.pdf import PDFParser
from src.ingestion.parsers.pdf_structured import StructuredPDFParser
from src.ingestion.pipeline import IngestionPipeline

BROCHURE_DIR = "processed/brochure_ingest"  # Output profile brochure_vlm (src/ingestion/brochure)

if TYPE_CHECKING:
    from src.ingestion.brochure.vlm import GeminiPageReader


def _chunker(config: IngestionConfig) -> FixedSizeChunker:
    figures = config.figures
    chunker = StructuredChunker if config.chunker == "structured" else FixedSizeChunker
    return chunker(
        chunk_size=config.chunk_size,
        chunk_overlap=config.chunk_overlap,
        figure_processing=PROCESSING_VERSION if figures.enabled else None,
    )


def make_chunker(settings: Settings) -> FixedSizeChunker:
    """Chỉ đọc config, không cần API key: build_index và export-only cũng tính đúng hash."""
    return _chunker(load_ingestion_config(settings.config_path))


def build_ingestion(
    settings: Settings,
    store: DocumentStore,
    *,
    indexer: Indexer | None = None,
    brochure_reader: GeminiPageReader | None = None,
) -> IngestionPipeline:
    config = load_ingestion_config(settings.config_path)
    figures = config.figures
    processor = None
    if figures.enabled:
        processor = FigureProcessor(config=figures, output_dir=settings.data_dir / "processed")
    parsers = None
    if config.chunker == "structured":
        pdf = StructuredPDFParser(figures.margin_top_pt, figures.margin_bottom_pt)
        parsers = (pdf, MarkdownParser(), OmHtmlParser())
    data_dir = settings.data_dir
    catalog = (
        ReviewedOCRCatalog(data_dir / REVIEW_LOCK, data_dir) if settings.reviewed_ocr else None
    )
    if catalog:
        if processor is not None:
            processor = OCRFigureProcessor(processor, catalog, data_dir / CROP_PLAN)
        native = parsers[0] if parsers else PDFParser()
        parsers = (ReviewedPDFParser(native, catalog), MarkdownParser(), OmHtmlParser())
    if brochure_reader is not None:
        # brochure_vlm: PDF đọc bằng VLM (ingestion/brochure), định dạng khác giữ parser thường
        brochure = BrochureVLMParser(
            brochure_reader, settings.data_dir / BROCHURE_DIR, config.chunk_size
        )
        parsers = (brochure, *(parsers or (PDFParser(), MarkdownParser())))
        # VLM đã đọc cả ảnh trang ở bước parse (kể cả chữ trong hình): bỏ bước cắt hình
        processor = None
    return IngestionPipeline(
        store,
        _chunker(config),
        parsers,
        figures=processor,
        indexer=indexer,
    )
