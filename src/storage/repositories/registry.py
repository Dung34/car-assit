"""Ghi/đọc danh mục xe, family và phiên bản tài liệu (migration 0016, docs/DATA.md)."""

from __future__ import annotations

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from src.domain.catalog import catalog_of, name_key
from src.domain.documents import Document
from src.domain.registry import DocumentVersion, Family, Registry, VehicleModel
from src.storage import tool_models as tm
from src.storage.models import (
    chunk_sets,
    chunks,
    document_aliases,
    document_families,
    document_vehicles,
    documents,
    validity_periods,
    vehicle_model_years,
    vehicle_models,
)
from src.storage.repositories.documents import DOCUMENT_COLUMNS

# Khóa advisory riêng cho ghi danh mục (snapshot dùng 4106001)
_LOCK_KEY = 4106013


class RegistryStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def apply(self, registry: Registry) -> dict[str, int]:
        """Upsert toàn bộ danh mục trong một transaction; trả số dòng theo loại.

        Phiên bản đã có trong DB được tìm theo `doc_id` hoặc một `legacy_ids` (trước khi đổi
        tên); bytes nguồn phải trùng checksum, khác thì phải đăng ký phiên bản mới.
        """
        families = {f.doc_family: f for f in registry.families}
        names = {v.model_key: v.name for v in registry.vehicles}
        counts = {"vehicles": 0, "families": 0, "inserted": 0, "updated": 0, "aliases": 0}
        with self.sessions.begin() as session:
            session.execute(select(func.pg_advisory_xact_lock(_LOCK_KEY)))
            for vehicle in registry.vehicles:
                values = {
                    "name": vehicle.name,
                    "brand": vehicle.brand,
                    "vehicle_group": vehicle.group.value,
                    "aliases": vehicle.aliases,
                    "status": vehicle.status,
                }
                session.execute(
                    insert(vehicle_models)
                    .values(model_key=vehicle.model_key, **values)
                    .on_conflict_do_update(index_elements=["model_key"], set_=values)
                )
                session.execute(
                    delete(vehicle_model_years).where(
                        vehicle_model_years.c.model_key == vehicle.model_key
                    )
                )
                if vehicle.model_years:
                    session.execute(
                        insert(vehicle_model_years),
                        [
                            {"model_key": vehicle.model_key, "model_year": year}
                            for year in vehicle.model_years
                        ],
                    )
                counts["vehicles"] += 1
            for family in registry.families:
                values = family.model_dump(mode="json", exclude={"doc_family"})
                session.execute(
                    insert(document_families)
                    .values(doc_family=family.doc_family, **values)
                    .on_conflict_do_update(index_elements=["doc_family"], set_=values)
                )
                counts["families"] += 1
            for doc in registry.documents:
                stored_id = _write_version(session, doc, families[doc.doc_family], names)
                counts["updated" if stored_id else "inserted"] += 1
                target = stored_id or doc.doc_id
                session.execute(
                    delete(document_vehicles).where(document_vehicles.c.doc_id == target)
                )
                if doc.applies_to:
                    session.execute(
                        insert(document_vehicles),
                        [
                            {
                                "doc_id": target,
                                "model_key": a.model,
                                "model_year_from": a.from_year,
                                "model_year_to": a.to_year,
                                "trims": a.trims,
                            }
                            for a in doc.applies_to
                        ],
                    )
                for old in set(doc.legacy_ids) - {target}:
                    session.execute(
                        insert(document_aliases)
                        .values(old_doc_id=old, doc_id=target)
                        .on_conflict_do_update(
                            index_elements=["old_doc_id"], set_={"doc_id": target}
                        )
                    )
                    counts["aliases"] += 1
        return counts

    def list_vehicles(self) -> list[dict]:
        """Danh mục xe kèm các đời xe đã biết, theo tên."""
        with self.sessions() as session:
            years: dict[str, list[int]] = {}
            for row in session.execute(
                select(vehicle_model_years).order_by(vehicle_model_years.c.model_year)
            ).mappings():
                years.setdefault(row["model_key"], []).append(row["model_year"])
            rows = session.execute(select(vehicle_models).order_by(vehicle_models.c.name))
            return [
                dict(row) | {"model_years": years.get(row["model_key"], [])}
                for row in rows.mappings()
            ]

    def vehicles(self) -> list[VehicleModel]:
        return [
            VehicleModel(
                model_key=row["model_key"],
                name=row["name"],
                brand=row["brand"],
                group=row["vehicle_group"],
                aliases=row["aliases"],
                status=row["status"],
                model_years=row["model_years"],
            )
            for row in self.list_vehicles()
        ]

    def catalog(self) -> tuple[list[dict], str]:
        """Danh mục xe hiện tại (dòng, hash), dạng chép vào snapshot khi tạo."""
        return catalog_of(self.vehicles())

    def replace_validity(self, doc_id: str, checksum: str, rows: list[dict]) -> None:
        """Thay toàn bộ khoảng hiệu lực của một văn bản; file phải gắn đúng checksum nguồn."""
        with self.sessions.begin() as session:
            self.replace_validity_in(session, doc_id, checksum, rows)

    @staticmethod
    def replace_validity_in(session, doc_id: str, checksum: str, rows: list[dict]) -> None:
        """Như `replace_validity`, trong transaction của người gọi."""
        stored = session.execute(
            select(documents.c.checksum_sha256).where(documents.c.doc_id == doc_id)
        ).scalar()
        if stored is None:
            raise ValueError(f"{doc_id}: chưa đăng ký phiên bản")
        if stored != checksum:
            raise ValueError(f"{doc_id}: khoảng hiệu lực duyệt cho bytes khác bản đã đăng ký")
        session.execute(delete(validity_periods).where(validity_periods.c.doc_id == doc_id))
        if rows:
            session.execute(insert(validity_periods), [r | {"doc_id": doc_id} for r in rows])

    @staticmethod
    def model_keys_in(session) -> dict[str, str]:
        """name_key(tên hoặc alias) → model_key của mọi mẫu xe."""
        keys = {}
        for row in session.execute(select(vehicle_models)).mappings():
            for name in (row["name"], row["model_key"], *row["aliases"]):
                keys[name_key(name)] = row["model_key"]
        return keys

    def chunked_documents(self, chunk_config_hash: str) -> set[str]:
        """Phiên bản đã có bộ chunk theo config này."""
        with self.sessions() as session:
            return set(
                session.execute(
                    select(chunk_sets.c.doc_id).where(
                        chunk_sets.c.chunk_config_hash == chunk_config_hash
                    )
                ).scalars()
            )

    def overview(self) -> list[dict]:
        """Mỗi phiên bản một dòng: family, xe áp dụng, trạng thái, số chunk, có fact batch."""
        chunk_counts = (
            select(chunks.c.doc_id, func.count().label("num_chunks"))
            .where(tm.CURRENT_SET)
            .group_by(chunks.c.doc_id)
            .subquery()
        )
        batches = select(tm.fact_batches.c.doc_id).distinct().subquery()
        statement = (
            select(
                documents.c.doc_id,
                documents.c.doc_family,
                documents.c.doc_type,
                documents.c.status,
                documents.c.version.label("version_label"),
                documents.c.effective_date,
                documents.c.published_date,
                documents.c.retrieved_at,
                document_families.c.scope,
                document_families.c.source_tier,
                func.coalesce(chunk_counts.c.num_chunks, 0).label("num_chunks"),
                batches.c.doc_id.is_not(None).label("has_facts"),
            )
            .outerjoin(document_families, document_families.c.doc_family == documents.c.doc_family)
            .outerjoin(chunk_counts, chunk_counts.c.doc_id == documents.c.doc_id)
            .outerjoin(batches, batches.c.doc_id == documents.c.doc_id)
            .order_by(documents.c.doc_family, documents.c.doc_id)
        )
        with self.sessions() as session:
            rows = [dict(row) for row in session.execute(statement).mappings()]
            applies: dict[str, list[dict]] = {}
            for row in session.execute(select(document_vehicles)).mappings():
                applies.setdefault(row["doc_id"], []).append(dict(row))
        for row in rows:
            row["applies_to"] = applies.get(row["doc_id"], [])
        return rows


def legacy_columns(applies_to, names: dict[str, str]) -> dict:
    """Cột cũ model/model_year (chunk metadata, đối chiếu OCR): chỉ khi một xe và một đời xe."""
    one = applies_to[0] if len(applies_to) == 1 else None
    return {
        "model": names.get(one.model) if one else None,
        "model_year": one.from_year if one and one.from_year == one.to_year else None,
    }


def _write_version(
    session: Session, doc: DocumentVersion, family: Family, names: dict[str, str]
) -> str | None:
    """Cập nhật dòng đã có (trả doc_id đang lưu) hoặc thêm dòng mới (trả None)."""
    ids = [doc.doc_id, *doc.legacy_ids]
    rows = session.execute(
        select(documents.c.doc_id, documents.c.checksum_sha256)
        .where(
            or_(
                documents.c.doc_id.in_(ids),
                documents.c.checksum_sha256 == doc.checksum_sha256,
            )
        )
        .with_for_update()
    ).all()
    if len(rows) > 1:
        raise ValueError(
            f"{doc.doc_id}: khớp nhiều dòng documents {sorted(r.doc_id for r in rows)}"
        )
    managed = {
        "doc_family": doc.doc_family,
        "status": doc.status,
        "version": doc.version_label,
        "title": doc.title,
        "effective_date": doc.effective_date,
        "effective_date_note": doc.effective_date_note,
        "published_date": doc.published_date,
    }
    if not rows:
        session.execute(
            insert(documents).values(
                doc_id=doc.doc_id,
                source_uri=doc.source_uri,
                format=doc.format.value,
                doc_type=family.doc_type.value,
                brand=family.publisher,
                market=doc.market,
                language=family.language.value,
                checksum_sha256=doc.checksum_sha256,
                retrieved_at=doc.retrieved_at,
                license_note=doc.license_note,
                **legacy_columns(doc.applies_to, names),
                **managed,
            )
        )
        return None
    stored_id, checksum = rows[0]
    if stored_id not in ids:
        raise ValueError(f"{doc.doc_id}: checksum đã thuộc {stored_id}; thêm vào legacy_ids")
    if checksum != doc.checksum_sha256:
        raise ValueError(f"{doc.doc_id}: checksum khác bản đã lưu {stored_id}; cần phiên bản mới")
    session.execute(
        update(documents)
        .where(documents.c.doc_id == stored_id)
        .values(**managed, updated_at=func.now())
    )
    return stored_id


def document_entries(session: Session, doc_ids) -> dict[str, dict]:
    """doc_id → {"document": cột `documents`, "version": thông tin phiên bản}, ghim vào snapshot."""
    versions = read_snapshot_version_catalog(session, set(doc_ids))
    rows = session.execute(select(*DOCUMENT_COLUMNS).where(documents.c.doc_id.in_(doc_ids)))
    return {
        row["doc_id"]: {
            "document": Document.model_validate(dict(row)).model_dump(mode="json"),
            "version": versions.get(row["doc_id"]),
        }
        for row in rows.mappings()
    }


def pinned_documents(session: Session, snapshot_id: str, *, chunked_only: bool = False):
    """Metadata tài liệu snapshot đã ghim (dạng `document_entries`). Snapshot tạo trước migration
    0027 chưa ghim thì đọc bảng `documents` hiện tại."""
    sd = tm.snapshot_documents
    query = select(sd.c.doc_id, sd.c.document).where(sd.c.snapshot_id == snapshot_id)
    if chunked_only:
        query = query.where(sd.c.set_key.is_not(None))
    rows = session.execute(query).all()
    pinned = {doc_id: entry for doc_id, entry in rows if entry is not None}
    return pinned | document_entries(session, {d for d, entry in rows if entry is None})


def read_snapshot_version_catalog(session: Session, doc_ids: set[str]) -> dict[str, dict]:
    """Đọc metadata phiên bản cho các tài liệu đã được ghim vào snapshot.

    Thành viên snapshot được duyệt lúc tạo bản phát hành. Retire trong danh mục hiện tại
    chỉ ảnh hưởng lần phát hành mới. Tài liệu chưa đăng ký family giữ cách lọc theo metadata cũ.
    """
    statement = (
        select(
            documents.c.doc_id,
            documents.c.doc_family,
            documents.c.published_date,
            documents.c.retrieved_at,
            document_families.c.scope,
        )
        .join(document_families, document_families.c.doc_family == documents.c.doc_family)
        .where(documents.c.doc_id.in_(doc_ids))
    )
    applies = (
        select(
            document_vehicles.c.doc_id,
            document_vehicles.c.model_key,
            document_vehicles.c.model_year_from,
            document_vehicles.c.model_year_to,
            vehicle_models.c.name,
            vehicle_models.c.aliases,
            vehicle_models.c.vehicle_group.label("group"),
        )
        .join(vehicle_models, vehicle_models.c.model_key == document_vehicles.c.model_key)
        .where(document_vehicles.c.doc_id.in_(doc_ids))
    )
    vehicles: dict[str, list[dict]] = {}
    for row in session.execute(applies.order_by(document_vehicles.c.model_key)).mappings():
        vehicles.setdefault(row["doc_id"], []).append(
            {k: v for k, v in row.items() if k != "doc_id"}
        )
    return {
        row["doc_id"]: {
            "doc_family": row["doc_family"],
            "scope": row["scope"],
            "status": "approved",
            "published_date": row["published_date"].isoformat() if row["published_date"] else None,
            "retrieved_at": row["retrieved_at"].isoformat(),
            "applies_to": vehicles.get(row["doc_id"], []),
        }
        for row in session.execute(statement).mappings()
    }
