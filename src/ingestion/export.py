"""Export một snapshot trong DB ra processed/ (JSONL + snapshot.json) để chạy eval không cần DB."""

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from src.core.files import atomic_write
from src.domain.documents import CONTRACT_VERSION, Chunk, Document
from src.ingestion.errors import IngestionError
from src.storage.repositories.snapshots import snapshot_entries


def export_snapshot(
    snapshot_id: str,
    documents: list[Document],
    chunks: list[Chunk],
    output_dir: Path,
    *,
    versions: Mapping[str, dict] | None = None,
    created_at: datetime | None = None,
) -> dict:
    """Ghi tài liệu và chunk mà snapshot `snapshot_id` ghim ra `output_dir` để chạy eval không cần
    DB. `versions`: doc_id → thông tin phiên bản (family, scope, xe áp dụng…) ghi kèm mỗi tài liệu
    để retrieval chọn bản hiện hành (docs/DATA.md mục 4)."""
    if not documents:
        raise IngestionError(f"Snapshot {snapshot_id} không có tài liệu nào có chunk")
    chunks = sorted(chunks, key=lambda c: (c.doc_id, c.seq))
    doc_ids = {d.doc_id for d in documents}
    if missing := doc_ids - {c.doc_id for c in chunks}:
        raise IngestionError(f"Thiếu chunk của tài liệu: {', '.join(sorted(missing))}")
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
    entries = snapshot_entries(sorted(documents, key=lambda d: d.doc_id), dict(versions or {}))
    result = {
        "snapshot_id": snapshot_id,
        "created_at": (created_at or datetime.now(UTC)).isoformat(),
        "contract_version": CONTRACT_VERSION,
        "documents": list(entries.values()),
        "chunks_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "num_documents": len(documents),
        "num_chunks": len(chunks),
        "chunks_file": "chunks.jsonl",
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    # Metadata is the completion marker. Readers verify chunks_sha256 during concurrent exports.
    atomic_write(output_dir / "chunks.jsonl", content)
    atomic_write(
        output_dir / "snapshot.json", json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    return result
