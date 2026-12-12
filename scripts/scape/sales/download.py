"""Download policy PDFs into a flat raw/sale-policies directory."""

from pathlib import Path

from scripts.scape.common.catalog import SourceEntry
from scripts.scape.common.http import download_source
from scripts.scape.common.paths import source_path
from scripts.scape.sales.schema import is_sales_pdf
from src.ingestion.validate import checksum_file


def collect(source: dict, meta: dict, data_dir: Path, refresh: bool = False) -> dict:
    entry = SourceEntry.model_validate(source)
    path = source_path(data_dir / "raw", entry)
    if not path.exists():
        for year in meta.get("legacy_archive_years", []):
            old = data_dir / "raw/sales-policies" / str(year) / f"{entry.doc_id}.pdf"
            if old.is_file():
                if not entry.checksum_sha256 or checksum_file(old) != entry.checksum_sha256:
                    raise ValueError("Legacy sales PDF checksum mismatch")
                path.parent.mkdir(parents=True, exist_ok=True)
                old.replace(path)
                break
    if path.is_file():
        if not entry.checksum_sha256 or checksum_file(path) != entry.checksum_sha256:
            raise ValueError("Existing sales PDF checksum differs from manifest; inspect it")
        if entry.retrieved_at is not None and not refresh:
            return {
                "doc_id": entry.doc_id,
                "status": "present",
                "checksum_sha256": entry.checksum_sha256,
                "retrieved_at": entry.retrieved_at.isoformat(),
                "bytes": path.stat().st_size,
                "final_uri": meta.get("final_uri"),
            }
    result = download_source(
        entry.source_uri,
        path,
        expected_checksum=entry.checksum_sha256,
        file_format="pdf",
        allowed_url=is_sales_pdf,
        expected_content_type="application/pdf",
        timeout=90,
    )
    return {
        "doc_id": entry.doc_id,
        "status": "downloaded",
        "checksum_sha256": result.checksum_sha256,
        "retrieved_at": entry.retrieved_at.isoformat()
        if entry.retrieved_at
        else result.retrieved_at,
        "bytes": result.bytes,
        "final_uri": result.final_uri,
    }
