"""Export a consistent DB read to JSONL and a reproducible snapshot description."""

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from src.domain.documents import CONTRACT_VERSION, Chunk, Document
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.errors import IngestionError


def _atomic_write(path: Path, content: str | bytes) -> None:
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="wb", delete=False) as output:
            temporary = output.name
            output.write(content.encode("utf-8") if isinstance(content, str) else content)
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def export_snapshot(
    documents: list[Document],
    chunks: list[Chunk],
    chunker: FixedSizeChunker,
    output_dir: Path,
    *,
    created_at: datetime | None = None,
) -> dict:
    if not documents:
        raise IngestionError("Cannot export an empty corpus")
    documents = sorted(documents, key=lambda d: d.doc_id)
    # read_snapshot already selects one config; reject rather than mislabel the snapshot.
    if any(c.chunk_config_hash != chunker.config_hash() for c in chunks):
        raise IngestionError(f"Chunks must all use chunk config {chunker.config_hash()}")
    chunks = sorted(chunks, key=lambda c: (c.doc_id, c.seq))
    doc_ids = {d.doc_id for d in documents}
    missing = doc_ids - {c.doc_id for c in chunks}
    if missing:
        raise IngestionError(
            f"Missing chunk config {chunker.config_hash()} for documents: "
            f"{', '.join(sorted(missing))}. "
            "Ingest these sources with the requested config before exporting"
        )
    if {c.doc_id for c in chunks} - doc_ids:
        raise IngestionError("Snapshot contains chunks without source documents")
    documents_by_id = {d.doc_id: d for d in documents}
    if len({c.chunk_id for c in chunks}) != len(chunks):
        raise IngestionError("Snapshot contains duplicate chunk IDs")
    for chunk in chunks:
        document = documents_by_id[chunk.doc_id]
        if any(
            getattr(chunk, field) != getattr(document, field)
            for field in ("doc_type", "model", "model_year", "language")
        ):
            raise IngestionError(f"Chunk metadata differs from document {document.doc_id}")
    content = "".join(chunk.model_dump_json() + "\n" for chunk in chunks)
    # Include semantic metadata so corrections cannot reuse a previous snapshot identity.
    source_entries = [d.model_dump(mode="json", exclude={"retrieved_at"}) for d in documents]
    identity = {
        "contract_version": CONTRACT_VERSION,
        "documents": source_entries,
        "chunking": chunker.configuration(),
        "chunks_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }
    digest = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:8]
    # Use source acquisition date, not export wall time, to retain IDs across reruns.
    acquisition_date = max(d.retrieved_at.astimezone(UTC).date() for d in documents).strftime(
        "%Y%m%d"
    )
    snapshot_id = f"snap-{acquisition_date}-{digest}"
    result = {
        "snapshot_id": snapshot_id,
        "created_at": (created_at or datetime.now(UTC)).isoformat(),
        **identity,
        "chunk_config_hash": chunker.config_hash(),
        "num_documents": len(documents),
        "num_chunks": len(chunks),
        "chunks_file": "chunks.jsonl",
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    # Metadata is the completion marker. Readers verify chunks_sha256 during concurrent exports.
    _atomic_write(output_dir / "chunks.jsonl", content)
    _atomic_write(
        output_dir / "snapshot.json", json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    return result
