"""Snapshot phát hành: tạo, đọc dữ kiện đã ghim; kiểm tra trước khi activate."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from src.core.privacy import mask_payload
from src.domain.documents import TOOL_ONLY_DOC_TYPES, Chunk, Document
from src.domain.tools import ToolFailure
from src.storage import tool_models as tm
from src.storage.models import chunk_embeddings, chunk_sets, chunks, documents
from src.storage.repositories.documents import CHUNK_COLUMNS
from src.storage.repositories.facts import digest
from src.storage.repositories.registry import document_entries, pinned_documents


def snapshot_entries(documents: list[Document], versions: dict[str, dict]) -> dict[str, dict]:
    """doc_id → metadata tài liệu kèm thông tin phiên bản, dạng retrieval và export dùng chung."""
    return {
        d.doc_id: d.model_dump(mode="json", exclude={"retrieved_at"}) | versions.get(d.doc_id, {})
        for d in documents
    }


class SnapshotStore:
    def __init__(self, sessions):
        self.sessions = sessions

    def active_id(self) -> str | None:
        with self.sessions() as session:
            return session.execute(
                select(tm.snapshots.c.snapshot_id).where(tm.snapshots.c.status == "active")
            ).scalar_one_or_none()

    def contents(self, snapshot_id: str) -> tuple[list[Document], list[Chunk], dict[str, dict]]:
        """Tài liệu có chunk, chunk của đúng bộ mà snapshot ghim, và thông tin phiên bản."""
        members = tm.snapshot_documents
        pinned = members.c.snapshot_id == snapshot_id
        with self.sessions() as session:
            session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            entries = pinned_documents(session, snapshot_id, chunked_only=True)
            served = [Document.model_validate(entries[d]["document"]) for d in sorted(entries)]
            pinned_chunks = chunks.join(
                members,
                (members.c.doc_id == chunks.c.doc_id) & (members.c.set_key == chunks.c.set_key),
            )
            rows = session.execute(
                select(*CHUNK_COLUMNS)
                .select_from(pinned_chunks)
                .where(pinned)
                .order_by(chunks.c.doc_id, chunks.c.seq)
            ).mappings()
            chunk_list = [Chunk.model_validate(dict(row)) for row in rows]
            versions = {d: e["version"] for d, e in entries.items() if e["version"]}
        return served, chunk_list, versions

    def create_snapshot(
        self,
        catalog: list[dict],
        catalog_hash: str,
        chunk_config_hash: str,
        embedding_model: str | None,
    ) -> str:
        with self.sessions.begin() as session:
            session.execute(select(func.pg_advisory_xact_lock(4106001)))
            # Chỉ phiên bản approved (DATA.md §7); mỗi tài liệu ghim bộ chunk mới nhất của config
            # hiện tại, chưa chạy lại theo config này thì bộ mới nhất đang có (snapshot trộn config)
            approved = dict(
                session.execute(
                    select(documents.c.doc_id, documents.c.doc_type).where(
                        documents.c.status == "approved"
                    )
                ).all()
            )
            batches = (
                session.execute(
                    select(tm.fact_batches)
                    .where(tm.fact_batches.c.doc_id.in_(approved))
                    .order_by(tm.fact_batches.c.revision)
                )
                .mappings()
                .all()
            )
            latest = {row["doc_id"]: row for row in batches}
            sets = dict(
                session.execute(
                    select(chunk_sets.c.doc_id, chunk_sets.c.set_key)
                    .where(chunk_sets.c.doc_id.in_(approved))
                    .order_by(
                        chunk_sets.c.doc_id,
                        (chunk_sets.c.chunk_config_hash == chunk_config_hash).desc(),
                        chunk_sets.c.revision.desc(),
                    )
                    .distinct(chunk_sets.c.doc_id)
                ).all()
            )
            # Nguồn chỉ cho tool không có chunk.
            requires_chunks = {
                doc_id for doc_id, kind in approved.items() if kind not in TOOL_ONLY_DOC_TYPES
            }
            if missing := requires_chunks - sets.keys():
                raise ValueError(f"Nguồn chưa có chunk: {', '.join(sorted(missing))}")
            if not latest and not sets:
                raise ValueError("Chưa có tài liệu/bảng được duyệt; chạy scripts.tool_data trước")
            members = {
                doc_id: {"set_key": sets.get(doc_id), "batch_id": latest[doc_id]["batch_id"]}
                if doc_id in latest
                else {"set_key": sets[doc_id], "batch_id": None}
                for doc_id in sorted(set(latest) | set(sets))
            }
            # Ghim metadata lúc phát hành: sửa ngày/xe áp dụng sau đó chờ snapshot sau
            frozen = document_entries(session, members)
            for doc_id, member in members.items():
                member["document"] = frozen[doc_id]
            # Version và alias phải được ánh xạ rõ ràng, không ghép theo tên file.
            selected = [row["batch_id"] for row in latest.values()]
            versions = (
                session.execute(
                    select(tm.vehicle_versions).where(tm.vehicle_versions.c.batch_id.in_(selected))
                )
                .mappings()
                .all()
            )
            known = {row["version_key"] for row in versions}
            models = {row["model"] for row in catalog}
            if any(row["model"] not in models for row in versions):
                raise ValueError("Phiên bản không thuộc mẫu xe trong catalog")
            version_models, version_lines, line_models = {}, {}, {}
            for row in versions:
                key, model = row["version_key"], row["model"]
                if key in version_models and version_models[key] != model:
                    raise ValueError("version_key ánh xạ tới nhiều mẫu xe")
                version_models[key] = model
                # Một phiên bản thuộc đúng một đời; một đời thuộc đúng một mẫu xe.
                if version_lines.setdefault(key, row["line_key"]) != row["line_key"]:
                    raise ValueError("version_key ánh xạ tới nhiều đời xe")
                if row["line_key"] and line_models.setdefault(row["line_key"], model) != model:
                    raise ValueError("line_key ánh xạ tới nhiều mẫu xe")
            for table in (
                tm.specs,
                tm.warranty_rules,
                tm.warranty_exclusions,
                tm.maintenance_schedules,
                tm.maintenance_items,
                tm.colors,
                tm.promotions,
                tm.vehicle_sections,
                tm.vehicle_images,
            ):
                rows = session.execute(
                    select(table).where(table.c.batch_id.in_(selected))
                ).mappings()
                for row in rows:
                    if row["model"] not in models:
                        raise ValueError("Dữ liệu không thuộc mẫu xe trong catalog")
                    if (
                        row.get("version_key")
                        and version_models.get(row["version_key"]) != row["model"]
                    ):
                        raise ValueError("Phiên bản không thuộc mẫu xe của thông số")
                    if row.get("line_key") and line_models.get(row["line_key"]) != row["model"]:
                        raise ValueError(f"Đời xe chưa khai báo hoặc khác mẫu: {row['line_key']}")
            for table in (tm.prices, tm.specs, tm.colors, tm.promotions):
                keys = set(
                    session.execute(
                        select(table.c.version_key).where(
                            table.c.batch_id.in_(selected), table.c.version_key.is_not(None)
                        )
                    ).scalars()
                )
                if keys - known:
                    raise ValueError(f"Chưa ánh xạ phiên bản: {', '.join(sorted(keys - known))}")
            identity = {
                "batches": sorted(selected),
                "chunk_sets": sorted(
                    f"{d}#{m['set_key']}" for d, m in members.items() if m["set_key"]
                ),
                "catalog_hash": catalog_hash,
                "chunk_config_hash": chunk_config_hash,
                "embedding_model": embedding_model,
                "documents": frozen,
            }
            snapshot_id = "tool-snap-" + digest(identity)[:24]
            parent = session.execute(
                select(tm.snapshots.c.snapshot_id).where(tm.snapshots.c.status == "active")
            ).scalar_one_or_none()
            created = session.execute(
                insert(tm.snapshots)
                .values(
                    snapshot_id=snapshot_id,
                    status="candidate",
                    parent_snapshot_id=parent,
                    chunk_config_hash=chunk_config_hash,
                    embedding_model=embedding_model,
                    catalog=catalog,
                    catalog_hash=catalog_hash,
                    created_at=datetime.now(UTC),
                )
                .on_conflict_do_nothing()
                .returning(tm.snapshots.c.snapshot_id)
            ).scalar_one_or_none()
            if created:
                session.execute(
                    insert(tm.snapshot_documents),
                    [{"snapshot_id": snapshot_id, "doc_id": d} | m for d, m in members.items()],
                )
            return snapshot_id

    def snapshot_rows(self, session, snapshot_id: str):
        row = (
            session.execute(
                select(tm.snapshots)
                .where(tm.snapshots.c.snapshot_id == snapshot_id)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise ValueError("Snapshot không tồn tại")
        members = (
            session.execute(
                select(tm.fact_batches.c.document_meta)
                .join(
                    tm.snapshot_documents,
                    tm.snapshot_documents.c.batch_id == tm.fact_batches.c.batch_id,
                )
                .where(tm.snapshot_documents.c.snapshot_id == snapshot_id)
            )
            .scalars()
            .all()
        )
        if any(meta["source_tier"] != "official" for meta in members):
            raise ToolFailure("not_permitted", "Snapshot người dùng không nhận dữ liệu synthetic")
        if row["embedding_model"]:
            required = set(
                session.execute(
                    select(chunks.c.chunk_id)
                    .join(
                        tm.snapshot_documents,
                        (tm.snapshot_documents.c.doc_id == chunks.c.doc_id)
                        & (tm.snapshot_documents.c.set_key == chunks.c.set_key),
                    )
                    .where(tm.snapshot_documents.c.snapshot_id == snapshot_id)
                ).scalars()
            )
            present = set(
                session.execute(
                    select(chunk_embeddings.c.chunk_id).where(
                        chunk_embeddings.c.chunk_id.in_(required),
                        chunk_embeddings.c.embedding_model == row["embedding_model"],
                    )
                ).scalars()
            )
            if required - present:
                raise ValueError("Snapshot thiếu vector; chạy scripts.build_index trước")
        return row

    def activate(self, snapshot_id: str, actor: str, reason: str) -> None:
        """Kích hoạt snapshot (bản đang active thành retired); khóa và audit cùng transaction."""
        if not reason.strip():
            raise ValueError("Kích hoạt snapshot cần lý do")
        with self.sessions.begin() as session:
            session.execute(select(func.pg_advisory_xact_lock(4106001)))
            row = self.snapshot_rows(session, snapshot_id)
            old = session.execute(
                select(tm.snapshots.c.snapshot_id).where(tm.snapshots.c.status == "active")
            ).scalar_one_or_none()
            if old == snapshot_id:
                return
            if old:
                session.execute(
                    update(tm.snapshots)
                    .where(tm.snapshots.c.snapshot_id == old)
                    .values(status="retired")
                )
            session.execute(
                update(tm.snapshots)
                .where(tm.snapshots.c.snapshot_id == snapshot_id)
                .values(status="active", activated_at=datetime.now(UTC))
            )
            session.execute(
                insert(tm.audit_log).values(
                    at=datetime.now(UTC),
                    actor=actor,
                    action="rollback" if row["status"] == "retired" else "activate",
                    target_id=snapshot_id,
                    details=mask_payload({"previous": old, "reason": reason}),
                )
            )
