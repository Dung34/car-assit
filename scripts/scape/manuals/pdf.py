"""Download original manual PDFs and preserve their acquisition metadata."""

import json
from datetime import datetime
from pathlib import Path

from scripts.scape.common.http import download_source
from src.ingestion.validate import checksum_file

from .api import is_manual_pdf
from .storage import atomic_json, document_id, manual_path, migrate_artifact


def collect(item: dict, data_dir: Path, previous: dict | None = None) -> dict:
    key = document_id(item)
    uri = item.get("pdf_url")
    if not is_manual_pdf(uri):
        raise ValueError("Rejected manual PDF URL")
    path = manual_path(data_dir, item)
    meta_path = path.with_suffix(".meta.json")
    known = previous or item
    expected = known.get("checksum_sha256")
    migrate_artifact(data_dir / "raw/manuals" / f"{key}.pdf", path, expected)
    if path.is_file():
        checksum = checksum_file(path)
        metadata = json.loads(meta_path.read_text()) if meta_path.is_file() else {}
        if not isinstance(metadata, dict):
            raise ValueError("Invalid manual PDF sidecar")
        retrieved_at = known.get("retrieved_at")
        if not expected or not retrieved_at:
            if metadata.get("source_uri") != uri or metadata.get("checksum_sha256") != checksum:
                raise ValueError("Existing PDF has no verified acquisition metadata")
            expected = expected or metadata.get("checksum_sha256")
            retrieved_at = retrieved_at or metadata.get("retrieved_at")
        if checksum != expected or not retrieved_at:
            raise ValueError("Local PDF checksum or acquisition metadata differs from manifest")
        acquired = datetime.fromisoformat(str(retrieved_at))
        if acquired.utcoffset() is None:
            raise ValueError("Manual acquisition time requires a timezone")
        retrieved_at = acquired.isoformat()
        status = "present"
        final_uri = metadata.get("final_uri")
    else:
        download = download_source(
            uri,
            path,
            expected_checksum=expected,
            file_format="pdf",
            allowed_url=is_manual_pdf,
            expected_content_type="application/pdf",
            timeout=90,
            max_bytes=200_000_000,
        )
        checksum, retrieved_at = download.checksum_sha256, download.retrieved_at
        final_uri, status = download.final_uri, "downloaded"
    result = {
        "doc_id": key,
        "source_uri": uri,
        "format": "pdf",
        "checksum_sha256": checksum,
        "retrieved_at": retrieved_at,
        "bytes": path.stat().st_size,
        "final_uri": final_uri,
        "local_path": str(path.relative_to(data_dir)),
        "status": status,
    }
    atomic_json(meta_path, result)
    return result
