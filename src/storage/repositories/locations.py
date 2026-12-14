"""Bảng locations: nhập lặp lại được trong transaction (ghi) và tra cứu cho tool địa điểm (đọc)."""

import hashlib

from sqlalchemy import bindparam, column, func, literal_column, or_, select, table, text, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from src.domain.locations import Location, LocationWriteResult
from src.storage.models import locations


class PostgresLocationStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def write_many(self, records: list[Location]) -> LocationWriteResult:
        with self.sessions.begin() as session:
            return self.write_many_in(session, records)

    @staticmethod
    def write_many_in(session, records: list[Location]) -> LocationWriteResult:
        """Như `write_many`, trong transaction của người gọi (duyệt địa điểm trên trang admin)."""
        counts = {"inserted": 0, "updated": 0, "unchanged": 0, "stale": 0}
        # Serialize imports for a source, including classification and all batches.
        for source in sorted({record.source for record in records}):
            key = int.from_bytes(hashlib.sha256(source.encode()).digest()[:8], signed=True)
            session.execute(select(func.pg_advisory_xact_lock(key)))
        for start in range(0, len(records), 500):
            batch = records[start : start + 500]
            keys = [(record.source, record.entity_id) for record in batch]
            existing = {
                (row.source, row.entity_id): row
                for row in session.execute(
                    select(
                        locations.c.source,
                        locations.c.entity_id,
                        locations.c.content_hash,
                        locations.c.retrieved_at,
                        locations.c.source_updated_at,
                    ).where(tuple_(locations.c.source, locations.c.entity_id).in_(keys))
                )
            }
            values = []
            for record in batch:
                old = existing.get((record.source, record.entity_id))
                if old and (
                    record.retrieved_at < old.retrieved_at
                    or (
                        record.source_updated_at is not None
                        and old.source_updated_at is not None
                        and record.source_updated_at < old.source_updated_at
                    )
                ):
                    counts["stale"] += 1
                    continue
                if old is None:
                    counts["inserted"] += 1
                elif record.content_hash == old.content_hash:
                    counts["unchanged"] += 1
                else:
                    counts["updated"] += 1
                values.append(record.model_dump(mode="python", exclude={"raw_payload"}))
            if values:
                statement = insert(locations).values(values)
                session.execute(
                    statement.on_conflict_do_update(
                        index_elements=[locations.c.source, locations.c.entity_id],
                        set_={
                            field: statement.excluded[field]
                            for field in Location.model_fields
                            if field not in {"source", "entity_id", "raw_payload"}
                        },
                    )
                )
        if counts["inserted"] or counts["updated"]:
            # Tên tỉnh suy từ địa chỉ (migration 0012), cùng transaction với dữ liệu mới
            session.execute(text("REFRESH MATERIALIZED VIEW location_province_names"))
        return LocationWriteResult(**counts)


# Materialized view (migration 0012): mã tỉnh của nguồn locator → tên tỉnh xuất hiện trong địa chỉ
_provinces = table(
    "location_province_names",
    column("province_id"),
    column("name_key"),
    column("display"),
    column("points"),
)
# Không bind khóa JSON: GROUP BY phải trùng nguyên văn biểu thức trong SELECT
_PROVINCE_ID = literal_column("locations.source_admin_codes ->> 'province_id'")
_MATCH_PROVINCES = text(
    r"""
WITH q AS (SELECT vn_search_key(:area) AS key)
SELECT q.key, p.province_id, p.name_key
FROM q LEFT JOIN location_province_names p ON q.key ~ ('\m' || p.name_key || '\M')
ORDER BY length(p.name_key) DESC NULLS LAST, p.points DESC
"""
)


class LocationQueries:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def _read_locations(self, query, timeout_s):
        with self.sessions.begin() as session:
            session.execute(
                select(
                    func.set_config("statement_timeout", str(max(1, int(timeout_s * 1000))), True)
                )
            )
            return [dict(r) for r in session.execute(query).mappings()]

    def match_provinces(self, area: str, *, timeout_s=10) -> tuple[str, list[dict]]:
        """(khu vực đã chuẩn hóa, các tên tỉnh có trong đó): tên dài khớp trước, rồi tỉnh nhiều
        điểm mang tên đó hơn (tên tỉnh cũ có thể nằm trong địa chỉ của hai mã)."""
        rows = self._read_locations(_MATCH_PROVINCES.bindparams(area=area), timeout_s)
        return (rows[0]["key"] if rows else "") or "", [r for r in rows if r["province_id"]]

    def province_names(self, province_ids: list[str], *, timeout_s=10) -> dict[str, str]:
        """Tên hiển thị của mỗi mã tỉnh: cách viết của tên nhiều điểm nhất."""
        rows = self._read_locations(
            select(_provinces.c.province_id, _provinces.c.display)
            .where(_provinces.c.province_id.in_(province_ids))
            .order_by(_provinces.c.province_id, _provinces.c.points.desc()),
            timeout_s,
        )
        names: dict[str, str] = {}
        for row in rows:
            names.setdefault(row["province_id"], row["display"])
        return names

    def area_anchors(self, term: str | None, province_id: str | None, *, timeout_s=10):
        """Điểm có tên/địa chỉ chứa `term` (nguyên từ, đã chuẩn hóa), gom theo tỉnh: số điểm và
        trung vị tọa độ. `term` None: mọi điểm của tỉnh."""
        province = _PROVINCE_ID
        query = select(
            province.label("province_id"),
            func.count().label("points"),
            func.percentile_cont(0.5).within_group(locations.c.latitude).label("lat"),
            func.percentile_cont(0.5).within_group(locations.c.longitude).label("lng"),
        ).where(locations.c.latitude.is_not(None), province.is_not(None))
        if term:
            pattern = func.concat(r"\m", bindparam("term", term), r"\M")  # Nguyên từ
            query = query.where(locations.c.search_text.op("~")(pattern))
        if province_id:
            query = query.where(province == province_id)
        return self._read_locations(
            query.group_by(province).order_by(func.count().desc()), timeout_s
        )

    def nearby_locations(
        self,
        type_codes: list[str],
        center: tuple[float, float],
        *,
        province_id: str | None = None,
        exclude_charging: tuple[str, ...] = (),
        limit=5,
        timeout_s=10,
    ):
        """Địa điểm của các mã loại, gần `center` nhất, kèm `distance_km` (haversine)."""
        lat, lng = center
        cosine = func.sin(func.radians(lat)) * func.sin(
            func.radians(locations.c.latitude)
        ) + func.cos(func.radians(lat)) * func.cos(func.radians(locations.c.latitude)) * func.cos(
            func.radians(locations.c.longitude - lng)
        )
        distance = 6371.0088 * func.acos(func.greatest(-1.0, func.least(1.0, cosine)))
        status = locations.c.attributes["charging_status"].astext
        query = select(locations, distance.label("distance_km")).where(
            locations.c.type_codes.overlap(type_codes),
            locations.c.latitude.is_not(None),
            locations.c.is_active.is_not(False),
        )
        if exclude_charging:
            query = query.where(or_(status.is_(None), status.not_in(exclude_charging)))
        if province_id:
            query = query.where(locations.c.source_admin_codes["province_id"].astext == province_id)
        return self._read_locations(query.order_by(distance).limit(limit), timeout_s)
