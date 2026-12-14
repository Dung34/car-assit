"""Nhập dữ kiện đã duyệt thành fact_batch bất biến; đăng ký nguồn chỉ dùng cho tool."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from src.domain.documents import TOOL_ONLY_DOC_TYPES, DocType, Document
from src.domain.sources import official_uri
from src.domain.structured import FACT_MODELS, ReviewedBundle
from src.storage import tool_models as tm
from src.storage.models import documents
from src.storage.repositories.documents import DOCUMENT_COLUMNS


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()
    ).hexdigest()


class FactStore:
    def __init__(self, sessions):
        self.sessions = sessions

    def import_bundle(self, bundle: ReviewedBundle, *, allow_synthetic: bool = False) -> str:
        with self.sessions.begin() as session:
            return self.import_bundle_in(session, bundle, allow_synthetic=allow_synthetic)

    def import_bundle_in(
        self, session, bundle: ReviewedBundle, *, allow_synthetic: bool = False
    ) -> str:
        """Như `import_bundle`, trong transaction của người gọi."""
        payload = bundle.model_dump(mode="json")
        batch_id = "batch-" + digest(payload)[:24]
        doc = (
            session.execute(
                select(*DOCUMENT_COLUMNS)
                .where(documents.c.doc_id == bundle.doc_id)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        if doc is None or doc["checksum_sha256"] != bundle.checksum_sha256:
            raise ValueError("Tài liệu chưa ingest hoặc checksum nguồn không khớp")
        if bundle.source_tier == "synthetic":
            if not allow_synthetic:
                raise ValueError("Dữ liệu synthetic chỉ được nhập khi bật chế độ kiểm thử")
        elif not official_uri(doc["source_uri"]):
            if not bundle.fee_rules or not official_uri(doc["source_uri"], government=True):
                raise ValueError("Nguồn không phải HTTPS của hãng hoặc văn bản nhà nước")
        if bundle.fee_rules and bundle.source_tier == "official":
            if not official_uri(doc["source_uri"], government=True):
                raise ValueError("Quy tắc thuế phí cần nguồn nhà nước")
        if (
            bundle.source_tier == "official"
            and any(getattr(bundle, kind) for kind in FACT_MODELS if kind != "fee_rules")
            and not official_uri(doc["source_uri"])
        ):
            raise ValueError("Dữ liệu xe cần nguồn chính hãng")
        meta = dict(doc)
        meta.update(
            doc_family=bundle.doc_family,
            source_tier=bundle.source_tier,
            effective_date=bundle.valid_from or doc["effective_date"],
        )
        meta = json.loads(json.dumps(meta, default=str))
        created = session.execute(
            insert(tm.fact_batches)
            .values(
                batch_id=batch_id,
                doc_id=bundle.doc_id,
                document_meta=meta,
                bundle=payload,
                reviewed_by=bundle.reviewed_by,
                created_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing()
            .returning(tm.fact_batches.c.batch_id)
        ).scalar_one_or_none()
        if created is None:
            return batch_id
        for kind in FACT_MODELS:
            rows = getattr(bundle, kind)
            values = [
                row.model_dump(mode="python")
                | {
                    "row_id": f"{batch_id}#{kind}#{seq:05d}",
                    "batch_id": batch_id,
                    "doc_id": bundle.doc_id,
                }
                for seq, row in enumerate(rows)
            ]
            if values:
                session.execute(insert(tm.FACT_TABLES[kind]), values)
        return batch_id

    def register_tool_source(self, document: Document) -> bool:
        """Đăng ký nguồn chỉ cho tool (`TOOL_ONLY_DOC_TYPES`): có dòng documents, không chunk.

        Trả True khi vừa thêm; đã có thì checksum phải khớp (không ghi đè nguồn đã đăng ký).
        """
        with self.sessions.begin() as session:
            return self.register_tool_source_in(session, document)

    def register_tool_source_in(self, session, document: Document) -> bool:
        if document.doc_type not in TOOL_ONLY_DOC_TYPES:
            allowed = ", ".join(sorted(TOOL_ONLY_DOC_TYPES))
            raise ValueError(f"Chỉ đăng ký không chunk cho nguồn chỉ dùng cho tool: {allowed}")
        government = document.doc_type == DocType.FEE_REGULATION
        if not official_uri(document.source_uri, government=government):
            raise ValueError(
                "Văn bản thuế phí cần nguồn nhà nước" if government else "Nguồn cần URL chính hãng"
            )
        created = session.execute(
            insert(documents)
            .values(**document.model_dump(), status="approved")
            .on_conflict_do_nothing(index_elements=[documents.c.doc_id])
            .returning(documents.c.doc_id)
        ).scalar_one_or_none()
        stored = session.execute(
            select(documents.c.checksum_sha256).where(documents.c.doc_id == document.doc_id)
        ).scalar_one()
        if stored != document.checksum_sha256:
            raise ValueError(f"{document.doc_id}: checksum khác bản đã đăng ký")
        return created is not None

    def registered(self, doc_id: str) -> bool:
        with self.sessions() as session:
            return (
                session.execute(
                    select(tm.fact_batches.c.batch_id)
                    .where(tm.fact_batches.c.doc_id == doc_id)
                    .limit(1)
                ).first()
                is not None
            )
