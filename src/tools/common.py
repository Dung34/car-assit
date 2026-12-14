"""Chuẩn hóa bằng chứng và tên xe; dùng chung cho tool đọc.

Tool bảng đọc SQL qua `ctx.queries` và dựng nguồn bằng `row_source()` từ cột `doc_*` của dòng.
"""

from datetime import date

from src.domain.catalog import name_key, resolve_model
from src.domain.tools import ToolContext, ToolResult, ToolSource
from src.domain.versions import current_versions, day, version_row
from src.retrieval.filters import allowed_doc_ids


def current_documents(ctx: ToolContext, documents: dict[str, dict], at: date) -> set[str]:
    """Bản hiện hành tại `at` của mỗi family, trong các tài liệu khớp bộ lọc (DATA.md §4)."""
    allowed = allowed_doc_ids(ctx.filters, documents) if ctx.filters and documents else None
    return current_versions(
        (
            version_row(doc_id, doc)
            for doc_id, doc in documents.items()
            if allowed is None or doc_id in allowed
        ),
        as_of=at,
    )


def current_facts(ctx: ToolContext, model: str, *kinds: str, at: date | None = None):
    """Dòng của các bảng `kinds` cho `model`, chỉ từ tài liệu hiện hành tại `at` (mặc định hôm
    nay): mỗi bảng một danh sách, theo thứ tự `kinds`."""
    if ctx.snapshot_id is None:
        return [[] for _ in kinds]
    current = current_documents(ctx, ctx.queries.documents(ctx.snapshot_id), at or ctx.as_of)
    return [
        [r for r in ctx.queries.model_facts(ctx.snapshot_id, kind, model) if r["doc_id"] in current]
        for kind in kinds
    ]


def row_source(row: dict, kind: str) -> ToolSource:
    """Nguồn của một dòng SQL (`VehicleQueries`): thông tin tài liệu nằm ở cột `doc_*`."""
    return ToolSource(
        kind="table",
        ref=f"table:{kind}/{row['row_id']}",
        doc_id=row["doc_id"],
        title=row.get("doc_title") or row["doc_id"],
        source_uri=row.get("doc_source_uri") or "",
        locator=row["source_locator"],
        quote=row["source_quote"][:300],
        effective_date=day(row.get("valid_from")) or day(row.get("doc_effective_date")),
        valid_to=day(row.get("valid_to")),
        retrieved_at=row.get("doc_retrieved_at"),
    )


def in_scope(rows: list[dict], ctx: ToolContext) -> list[dict]:
    """Giữ dòng thuộc `doc_ids` của bộ lọc request (vd. /tools có filters); tool không nới rộng."""
    if ctx.filters is None or ctx.filters.doc_ids is None:
        return rows
    allowed = set(ctx.filters.doc_ids)
    return [r for r in rows if r["doc_id"] in allowed]


def row_sources(rows, kind) -> list[ToolSource]:
    return list({s.ref: s for s in (row_source(row, kind) for row in rows)}.values())


def need(*fields: str, result=None) -> ToolResult:
    return ToolResult(status="need_info", missing_fields=list(fields), result=result or {})


def no_data(message: str) -> ToolResult:
    return ToolResult(status="no_data", warnings=[message])


def model_for(value: str | None, ctx: ToolContext):
    """Tên mẫu chuẩn trong catalog của snapshot; ngoài bộ lọc xe của request thì None."""
    if not value:
        return None
    catalog = ctx.catalog
    resolved = resolve_model(value, catalog)
    if ctx.filters and ctx.filters.model:
        scope = resolve_model(ctx.filters.model, catalog) or ctx.filters.model
        if resolved and name_key(scope) != name_key(resolved):
            return None
    return resolved


def resolve_line(value: str, lines: dict[str, str]) -> str | None:
    """Khớp đúng line_key/line_name, hoặc đuôi tên duy nhất ("All New" → "VF 8 All New")."""
    key = name_key(value)
    if not key:
        return None
    exact = [k for k, n in lines.items() if key in (name_key(k), name_key(n))]
    if exact:
        return exact[0] if len(exact) == 1 else None
    tail = [k for k, n in lines.items() if name_key(n).endswith(key)]
    return tail[0] if len(tail) == 1 else None
