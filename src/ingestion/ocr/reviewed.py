"""Read pinned Git transcripts as PDF pages; no dependency on local OCR run folders."""

import hashlib
import json
from pathlib import Path

from src.core.files import checksum_file as sha256
from src.domain.catalog import same_model
from src.domain.documents import PageText, ParsedDocument
from src.ingestion.errors import IngestionError
from src.ingestion.ocr import text as ocr_text
from src.ingestion.ocr.text import _blocks, clean_transcript
from src.ingestion.validate import validate_source

# Bản chữ OCR đã duyệt nằm cùng dữ liệu đã duyệt khác; đường dẫn trong lock tương đối với DATA_DIR
REVIEW_LOCK = Path("reviewed/ocr/documents.json")
OCR_PAGE_MARKER = "reviewed_ocr_source"


class ReviewedOCRCatalog:
    def __init__(self, lock_path: Path, root: Path):
        self.root = Path(root).resolve()
        self.lock_path = Path(lock_path)
        lock = json.loads(self.lock_path.read_text(encoding="utf-8"))
        if lock.get("schema_version") != 1 or not lock.get("documents"):
            raise IngestionError("Invalid reviewed OCR input lock")
        self.entries = {}
        self._resolved = {}
        self.ids = {}
        for entry in lock["documents"]:
            doc = entry["document"]
            digest = doc["checksum_sha256"]
            if digest in self.entries or doc["doc_id"] in self.ids:
                raise IngestionError("Duplicate reviewed OCR identity")
            self.entries[digest] = entry
            self.ids[doc["doc_id"]] = digest

    def _path(self, relative):
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise IngestionError("Reviewed OCR path escapes repository")
        return path

    def fingerprint(self, entry, document):
        payload = {
            "source": entry,
            "document": document.model_dump(mode="json", exclude={"retrieved_at"}),
        }
        return hashlib.sha256(
            (
                json.dumps(payload, sort_keys=True, ensure_ascii=False)
                + sha256(Path(__file__))
                + sha256(Path(ocr_text.__file__))
            ).encode("utf-8")
        ).hexdigest()

    def entry_for(self, document):
        if document in self._resolved:
            return self._resolved[document]
        expected = self.ids.get(document.doc_id)
        if expected is not None and expected != document.checksum_sha256:
            raise IngestionError("Source changed: reviewed OCR requires a matching PDF checksum")
        entry = self.entries.get(document.checksum_sha256)
        if entry:
            source_model = entry["document"].get("model")
            if not document.model or not same_model(document.model, source_model):
                raise IngestionError("Reviewed OCR source belongs to a different vehicle")
            if document.doc_type != entry["document"]["doc_type"]:
                raise IngestionError("Reviewed OCR document type conflicts with registered source")
        if len(self._resolved) >= 128:
            self._resolved.clear()
        self._resolved[document] = entry
        return entry

    def parse(self, path, document, *, source_validated=False):
        entry = self.entry_for(document)
        if entry is None:
            raise IngestionError("No reviewed OCR registered for this PDF")
        if not source_validated:
            validate_source(path, document)
        log_path = self._path(entry["review_log"])
        expected_log = entry["pinned_files"].get(entry["review_log"])
        if not expected_log or sha256(log_path) != expected_log:
            raise IngestionError("Reviewed OCR log checksum mismatch")
        log = json.loads(log_path.read_text(encoding="utf-8"))
        records = log["pages"] if isinstance(log, dict) else log
        count = entry["page_count"]
        if sorted(row["pdf_page"] for row in records) != list(range(1, count + 1)):
            raise IngestionError("Incomplete reviewed OCR page log")
        pages = []
        for n in range(1, count + 1):
            transcript = log_path.parent / f"pdf-{n:03}.txt"
            if not transcript.is_file() or sha256(transcript) != entry["page_text_sha256"][str(n)]:
                raise IngestionError(f"Reviewed OCR transcript missing/changed: PDF {n}")
            warnings = [
                OCR_PAGE_MARKER,
                "OCR independent approval pending; not approved structured facts",
                "Vehicle year/trim/effective date are not verified by OCR",
                *entry.get("page_warnings", {}).get(str(n), []),
            ]
            printed = entry.get("printed_pages", {}).get(str(n))
            excluded = entry.get("excluded_pages", {}).get(str(n))
            if excluded:
                pages.append(PageText(page=n, text="", warnings=[*warnings, str(excluded)]))
                continue
            text = clean_transcript(transcript.read_text(encoding="utf-8"))
            context = f"{document.title} | PDF {n}"
            if printed is not None:
                context += f" | trang in {printed}"
            context += "\n[CẢNH BÁO NGUỒN: " + "; ".join(warnings[1:]) + "]"
            pages.append(
                PageText(
                    page=n,
                    page_label=str(printed) if printed is not None else None,
                    text=text,
                    blocks=_blocks(text, context),
                    warnings=warnings,
                )
            )
        return ParsedDocument(
            document=document, pages=pages, processing_revision=self.fingerprint(entry, document)
        )


class ReviewedPDFParser:
    """Registered source checksums use review text; other PDFs keep their native parser."""

    formats = ("pdf",)

    def __init__(self, native, catalog):
        self.native, self.catalog = native, catalog

    def parse(self, path, document, *, source_validated=False):
        if self.catalog.entry_for(document) is not None:
            return self.catalog.parse(path, document, source_validated=source_validated)
        return self.native.parse(path, document)
