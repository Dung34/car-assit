"""Read validated collector catalogs and hand local files to ingestion; no network or writes."""

import logging
from pathlib import Path

import yaml

from scripts.scape.common.catalog import SourceEntry
from scripts.scape.common.paths import source_path
from scripts.scape.sales.schema import SalesManifest
from scripts.scape.warranty.schema import WarrantyManifest
from src.domain.documents import Document

logger = logging.getLogger(__name__)


def load_manifest(path: Path) -> list[Document]:
    """Validate all catalog entries, then select sources with acquisition metadata."""
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "discovery" in payload:
        if "validity" in payload or (
            isinstance(payload["discovery"], dict) and "pages" not in payload["discovery"]
        ):
            catalog = SalesManifest.model_validate(payload)
        else:
            catalog = WarrantyManifest.model_validate(payload)
        sources = catalog.sources
    elif isinstance(payload, dict) and set(payload) == {"sources"}:
        if not isinstance(payload["sources"], list):
            raise ValueError("Manifest sources must be a list")
        sources = [SourceEntry.model_validate(item) for item in payload["sources"]]
    else:
        raise ValueError("Manifest must contain a sources list or a supported collector catalog")
    if len({entry.doc_id for entry in sources}) != len(sources):
        raise ValueError("Duplicate doc_id in manifest")
    checksums = [entry.checksum_sha256 for entry in sources if entry.checksum_sha256 is not None]
    if len(set(checksums)) != len(checksums):
        raise ValueError("Duplicate checksum in manifest")
    documents = []
    for entry in sources:
        if entry.checksum_sha256 is None or entry.retrieved_at is None:
            logger.warning("Skipping source without checksum/acquisition time: %s", entry.doc_id)
            continue
        documents.append(Document.model_validate(entry.model_dump(mode="json")))
    return documents


def load_local_inputs(path: Path, data_dir: Path) -> list[tuple[Path, Document]]:
    """Resolve ready files without fetching them or changing the catalog."""
    inputs = [(source_path(data_dir / "raw", doc), doc) for doc in load_manifest(path)]
    for source, document in inputs:
        if not source.is_file() or source.stat().st_size == 0:
            raise ValueError(
                f"{document.doc_id}: local source is missing or empty: {source}; "
                "run the collector before ingestion"
            )
    return inputs
