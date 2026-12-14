"""Truy vấn bảng dữ kiện cho tool: mỗi hàm một câu SQL có WHERE, trong phạm vi một snapshot.

Không tải cả dataset. Thông tin nguồn để trích dẫn (tiêu đề, URL, thời điểm thu thập) lấy bằng join
`fact_batches.document_meta` trong cùng truy vấn, cột có tiền tố `doc_`.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import and_, func, or_, select

from src.storage import tool_models as tm
from src.storage.repositories.registry import pinned_documents

_META = tm.fact_batches.c.document_meta


def _meta_columns():
    return [
        _META["title"].astext.label("doc_title"),
        _META["source_uri"].astext.label("doc_source_uri"),
        _META["retrieved_at"].astext.label("doc_retrieved_at"),
        _META["effective_date"].astext.label("doc_effective_date"),
    ]


def _in_snapshot(table, snapshot_id: str):
    members = select(tm.snapshot_documents.c.batch_id).where(
        tm.snapshot_documents.c.snapshot_id == snapshot_id
    )
    return table.c.batch_id.in_(members)


def _current(table, at: date):
    return [table.c.valid_from <= at, or_(table.c.valid_to.is_(None), table.c.valid_to >= at)]


def _line(table, line_key: str | None):
    # Dòng không gắn đời (line_key NULL) áp dụng cho mọi đời của mẫu.
    if line_key is None:
        return []
    return [or_(table.c.line_key == line_key, table.c.line_key.is_(None))]


class VehicleQueries:
    def __init__(self, sessions, timeout_ms: int = 10000):
        self.sessions = sessions
        self.timeout_ms = timeout_ms

    def _all(self, query) -> list[dict]:
        with self.sessions() as session:
            session.execute(
                select(func.set_config("statement_timeout", str(self.timeout_ms), True))
            )
            return [dict(row) for row in session.execute(query).mappings()]

    def _rows(self, table, snapshot_id: str, *conditions, order_by=()) -> list[dict]:
        query = (
            select(table, *_meta_columns())
            .join(tm.fact_batches, tm.fact_batches.c.batch_id == table.c.batch_id)
            .where(_in_snapshot(table, snapshot_id), *conditions)
            .order_by(*order_by)
        )
        return self._all(query)

    def snapshot(self, snapshot_id: str | None = None) -> dict | None:
        """Snapshot được chỉ định, mặc định snapshot active: chỉ id và catalog."""
        s = tm.snapshots.c
        query = select(s.snapshot_id, s.catalog).where(
            s.snapshot_id == snapshot_id if snapshot_id else s.status == "active"
        )
        rows = self._all(query)
        return rows[0] if rows else None

    def documents(self, snapshot_id: str) -> dict[str, dict]:
        """doc_id → metadata mọi tài liệu của snapshot (không có dữ kiện hay chunk): cột
        `documents`, `document_meta` của batch đã ghim, thông tin phiên bản để chọn bản hiện hành.
        """
        sd, fb = tm.snapshot_documents, tm.fact_batches
        with self.sessions() as session:
            session.execute(
                select(func.set_config("statement_timeout", str(self.timeout_ms), True))
            )
            entries = pinned_documents(session, snapshot_id)
            meta = dict(
                session.execute(
                    select(fb.c.doc_id, fb.c.document_meta)
                    .join(sd, sd.c.batch_id == fb.c.batch_id)
                    .where(sd.c.snapshot_id == snapshot_id)
                ).all()
            )
            return {
                doc_id: entry["document"] | meta.get(doc_id, {}) | (entry["version"] or {})
                for doc_id, entry in entries.items()
            }

    def model_facts(self, snapshot_id: str, kind: str, model: str) -> list[dict]:
        """Mọi dòng của một bảng dữ kiện cho một mẫu (vd. `warranty_rules`), mọi phiên bản tài
        liệu trong snapshot; tool tự chọn bản hiện hành theo ngày."""
        table = tm.FACT_TABLES[kind]
        return self._rows(table, snapshot_id, table.c.model == model, order_by=[table.c.row_id])

    def lines(self, snapshot_id: str) -> list[dict]:
        """(model, line_key, line_name) của mọi đời xe trong snapshot; dùng nhận tên đời xe."""
        v = tm.vehicle_versions
        query = (
            select(v.c.model, v.c.line_key, v.c.line_name)
            .where(_in_snapshot(v, snapshot_id), v.c.line_key.is_not(None))
            .distinct()
        )
        return self._all(query)

    def versions(self, snapshot_id: str, model: str) -> list[dict]:
        v = tm.vehicle_versions
        return self._rows(v, snapshot_id, v.c.model == model, order_by=[v.c.version_key])

    def prices(self, snapshot_id: str, version_keys: list[str]) -> list[dict]:
        """Mọi dòng giá (cả lịch sử) của các phiên bản; chọn theo ngày bằng `select_prices`."""
        if not version_keys:
            return []
        p = tm.prices
        return self._rows(
            p, snapshot_id, p.c.version_key.in_(version_keys), order_by=[p.c.valid_from]
        )

    def colors(self, snapshot_id: str, model: str, line_key: str | None) -> list[dict]:
        c = tm.colors
        return self._rows(
            c, snapshot_id, c.c.model == model, *_line(c, line_key), order_by=[c.c.row_id]
        )

    def promotions(
        self, snapshot_id: str, model: str, line_key: str | None, at: date
    ) -> list[dict]:
        p = tm.promotions
        return self._rows(
            p,
            snapshot_id,
            p.c.model == model,
            *_line(p, line_key),
            *_current(p, at),
            order_by=[p.c.row_id],
        )

    def sections(
        self, snapshot_id: str, model: str, line_key: str | None, sections: list[str]
    ) -> list[dict]:
        s = tm.vehicle_sections
        return self._rows(
            s,
            snapshot_id,
            s.c.model == model,
            *_line(s, line_key),
            s.c.section.in_(sections),
            order_by=[s.c.line_key, s.c.section, s.c.seq],
        )

    def specs(
        self,
        snapshot_id: str,
        model: str,
        version_keys: list[str],
        attributes: list[str] | None = None,
    ) -> list[dict]:
        s = tm.specs
        conditions = [
            s.c.model == model,
            or_(s.c.version_key.is_(None), s.c.version_key.in_(version_keys)),
        ]
        if attributes:
            conditions.append(s.c.attribute.in_(attributes))
        return self._rows(s, snapshot_id, *conditions, order_by=[s.c.attribute])

    def cheapest_prices(
        self,
        snapshot_id: str,
        at: date,
        models: list[str] | None = None,
        budget_min: int | None = None,
        budget_max: int | None = None,
        version_keys: list[str] | None = None,
    ) -> list[dict]:
        """Giá niêm yết thấp nhất đang hiệu lực của từng (mẫu, đời), lọc khoảng giá trong SQL.
        `version_keys`: chỉ xét các phiên bản này (phiên bản đạt điều kiện thông số).

        Chỉ xét giá `date_basis = unspecified`: giá theo ngày cọc/hóa đơn cần ngày cụ thể.
        """
        v, p = tm.vehicle_versions, tm.prices
        cheapest = (
            select(
                v.c.model,
                v.c.line_key,
                v.c.line_name,
                v.c.version_key,
                v.c.version_name,
                p.c.list_price_vnd,
                p.c.vat_included,
                p.c.row_id,
                p.c.doc_id,
                p.c.source_locator,
                p.c.source_quote,
                p.c.from_image,
                p.c.valid_from,
                p.c.valid_to,
                *_meta_columns(),
            )
            .join(p, p.c.version_key == v.c.version_key)
            .join(tm.fact_batches, tm.fact_batches.c.batch_id == p.c.batch_id)
            .where(
                _in_snapshot(v, snapshot_id),
                _in_snapshot(p, snapshot_id),
                p.c.date_basis == "unspecified",
                *_current(p, at),
                *([v.c.model.in_(models)] if models is not None else []),
                *([v.c.version_key.in_(version_keys)] if version_keys is not None else []),
            )
            .distinct(v.c.model, v.c.line_key)
            .order_by(v.c.model, v.c.line_key, p.c.list_price_vnd)
            .subquery()
        )
        query = select(cheapest)
        if budget_min is not None:
            query = query.where(cheapest.c.list_price_vnd >= budget_min)
        if budget_max is not None:
            query = query.where(cheapest.c.list_price_vnd <= budget_max)
        return self._all(query.order_by(cheapest.c.list_price_vnd))

    def fee_rules(self, snapshot_id: str, regions: list[str], at: date) -> list[dict]:
        f = tm.fee_rules
        return self._rows(
            f, snapshot_id, f.c.region.in_(regions), *_current(f, at), order_by=[f.c.fee_type]
        )

    def images_for_refs(self, snapshot_id: str, refs: list[str]) -> list[dict]:
        """Ảnh của các nguồn được trích, kèm `cited_ref` để giữ thứ tự trích dẫn.

        `table:colors/<row_id>` → MỌI ảnh màu của cùng (mẫu, đời), mỗi ảnh kèm nhóm màu/hex/phụ
        phí của chính màu đó (join theo `source_locator`); `table:vehicle_sections/<row_id>` của
        mục ngoại/nội thất → ảnh cùng (mẫu, đời, mục). Nguồn khác không có ảnh.
        """
        i = tm.vehicle_images
        color_ids = [r.removeprefix("table:colors/") for r in refs if r.startswith("table:colors/")]
        section_ids = [
            r.removeprefix("table:vehicle_sections/")
            for r in refs
            if r.startswith("table:vehicle_sections/")
        ]
        rows: list[dict] = []
        if color_ids:
            # Trích một màu → mọi ảnh màu của đúng (mẫu, đời) đó, cho bộ chọn màu trên giao diện.
            cited = tm.colors.alias("cited")
            c = tm.colors
            rows += self._all(
                select(
                    i,
                    c.c.color_group,
                    c.c.hex,
                    c.c.surcharge_vnd,
                    ("table:colors/" + cited.c.row_id).label("cited_ref"),
                )
                .join(
                    c,
                    and_(
                        c.c.batch_id == i.c.batch_id,
                        c.c.source_locator == i.c.source_locator,
                    ),
                )
                .join(
                    cited,
                    and_(
                        cited.c.model == i.c.model,
                        cited.c.line_key.is_not_distinct_from(i.c.line_key),
                    ),
                )
                .where(
                    _in_snapshot(i, snapshot_id),
                    _in_snapshot(cited, snapshot_id),
                    i.c.context == "color",
                    cited.c.row_id.in_(color_ids),
                )
                .order_by(i.c.seq)
            )
        if section_ids:
            s = tm.vehicle_sections
            rows += self._all(
                select(i, ("table:vehicle_sections/" + s.c.row_id).label("cited_ref"))
                .join(
                    s,
                    and_(
                        s.c.model == i.c.model,
                        s.c.line_key.is_not_distinct_from(i.c.line_key),
                        s.c.section == i.c.context,
                    ),
                )
                .where(
                    _in_snapshot(i, snapshot_id),
                    _in_snapshot(s, snapshot_id),
                    s.c.row_id.in_(section_ids),
                )
                .order_by(i.c.seq)
            )
        return rows

    def version_specs(
        self, snapshot_id: str, models: list[str], attributes: list[str]
    ) -> list[dict]:
        """Thông số số (`value_num`) theo từng phiên bản để lọc; dòng cấp mẫu (version_key NULL)
        áp cho mọi phiên bản của mẫu. `for_version` là phiên bản được áp."""
        s, v = tm.specs, tm.vehicle_versions
        query = (
            select(s, v.c.version_key.label("for_version"), v.c.version_name, *_meta_columns())
            .join(
                v,
                and_(
                    v.c.model == s.c.model,
                    or_(s.c.version_key.is_(None), s.c.version_key == v.c.version_key),
                ),
            )
            .join(tm.fact_batches, tm.fact_batches.c.batch_id == s.c.batch_id)
            .where(
                _in_snapshot(s, snapshot_id),
                _in_snapshot(v, snapshot_id),
                s.c.model.in_(models),
                s.c.attribute.in_(attributes),
                s.c.value_num.is_not(None),
            )
        )
        return self._all(query)

    def cover_images(self, snapshot_id: str) -> dict[str, str]:
        """Mẫu xe → checksum ảnh màu đầu tiên; mẫu chưa có ảnh màu thì không có trong kết quả."""
        i = tm.vehicle_images.c
        rows = self._all(
            select(i.model, i.checksum_sha256)
            .distinct(i.model)
            .where(_in_snapshot(tm.vehicle_images, snapshot_id), i.context == "color")
            .order_by(i.model, i.seq, i.row_id)
        )
        return {row["model"]: row["checksum_sha256"] for row in rows}

    def image(self, snapshot_id: str, checksum: str) -> dict | None:
        """Một ảnh theo checksum, chỉ khi thuộc snapshot; để route phục vụ file."""
        i = tm.vehicle_images
        rows = self._all(
            select(i.c.local_path, i.c.content_type)
            .where(_in_snapshot(i, snapshot_id), i.c.checksum_sha256 == checksum)
            .limit(1)
        )
        return rows[0] if rows else None
