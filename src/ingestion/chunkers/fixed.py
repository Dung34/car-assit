"""Deterministic character windows, bounded by a physical page or Markdown H1 section."""

import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass

from src.domain.documents import Chunk, PageText, ParsedDocument


@dataclass(frozen=True)
class FixedSizeChunker:
    chunk_size: int = 800
    chunk_overlap: int = 100
    # Bật xử lý hình: thêm vào config để ra hash mới, đổi prompt/model không gây conflict chunk
    figure_processing: str | None = None
    name = "fixed"

    def __post_init__(self) -> None:
        if type(self.chunk_size) is not int or type(self.chunk_overlap) is not int:
            raise ValueError("Chunk size and overlap must be integers")
        if self.chunk_size <= 0 or not 0 <= self.chunk_overlap < self.chunk_size:
            raise ValueError("Require chunk_size > 0 and 0 <= chunk_overlap < chunk_size")

    def configuration(self) -> dict[str, str | int]:
        configuration: dict[str, str | int] = {
            "chunker": self.name,
            "version": 2,
            "processing_version": "nfc-nul-markdown-headings-v2",
            "boundary": "page_or_heading_region",
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
        }
        if self.figure_processing is not None:
            configuration["figure_processing"] = self.figure_processing
        return configuration

    def config_hash(self) -> str:
        payload = json.dumps(self.configuration(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:8]

    def _contents(self, page: PageText) -> Iterator[str]:
        start = 0
        while start < len(page.text):
            end = min(start + self.chunk_size, len(page.text))
            content = page.text[start:end]
            if content.strip():
                yield content
            if end == len(page.text):
                break
            start = end - self.chunk_overlap

    def chunk(self, parsed: ParsedDocument) -> list[Chunk]:
        result: list[Chunk] = []
        config_hash = self.config_hash()
        document = parsed.document
        for page in parsed.pages:
            for content in self._contents(page):
                seq = len(result)
                if seq > 99999:
                    raise ValueError("Document exceeds the contract's 5-digit chunk sequence")
                result.append(
                    Chunk(
                        chunk_id=f"{document.doc_id}#{config_hash}#{seq:05d}",
                        doc_id=document.doc_id,
                        seq=seq,
                        text=content,
                        page_start=page.page,
                        page_end=page.page,
                        section_path=page.section_path,
                        section_id=page.section_id,
                        chunker=self.name,
                        chunk_config_hash=config_hash,
                        doc_type=document.doc_type,
                        model=document.model,
                        model_year=document.model_year,
                        language=document.language,
                    )
                )
        return result
