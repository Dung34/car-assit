"""Collect original warranty PDFs; acquisition metadata lives in the manifest."""

from datetime import datetime
from pathlib import Path

from scripts.scape.common.catalog import SourceEntry
from scripts.scape.common.http import download_source
from scripts.scape.common.paths import source_path
from scripts.scape.warranty.schema import is_warranty_pdf
from src.ingestion.validate import checksum_file


def collect(source: dict, metadata: dict, data_dir: Path, refresh: bool = False) -> dict:
    entry = SourceEntry.model_validate(source)
    path = source_path(data_dir / "raw", entry)
    legacy_slug = metadata.get("legacy_slug")
    if legacy_slug and not path.exists():
        legacy = data_dir / "raw/warranty-books" / f"{legacy_slug}.pdf"
        if legacy.is_file():
            if not entry.checksum_sha256 or checksum_file(legacy) != entry.checksum_sha256:
                raise ValueError("Legacy warranty PDF checksum mismatch")
            path.parent.mkdir(parents=True, exist_ok=True)
            legacy.replace(path)
    if path.is_file():
        if not entry.checksum_sha256 or checksum_file(path) != entry.checksum_sha256:
            raise ValueError("Existing warranty PDF checksum differs from manifest; inspect it")
        if entry.retrieved_at is not None and not refresh:
            return {
                "doc_id": entry.doc_id,
                "status": "present",
                "checksum_sha256": entry.checksum_sha256,
                "retrieved_at": entry.retrieved_at.isoformat(),
                "final_uri": metadata.get("final_uri"),
                "bytes": path.stat().st_size,
                "local_path": str(path.relative_to(data_dir)),
            }
    result = download_source(
        entry.source_uri,
        path,
        expected_checksum=entry.checksum_sha256,
        file_format="pdf",
        allowed_url=is_warranty_pdf,
        expected_content_type="application/pdf",
        timeout=90,
    )
    acquired = entry.retrieved_at.isoformat() if entry.retrieved_at else result.retrieved_at
    # Keep the original acquisition time for an already registered unchanged PDF.
    return {
        "doc_id": entry.doc_id,
        "status": "downloaded",
        "checksum_sha256": result.checksum_sha256,
        "retrieved_at": datetime.fromisoformat(acquired).isoformat(),
        "final_uri": result.final_uri,
        "bytes": result.bytes,
        "local_path": str(path.relative_to(data_dir)),
    }
