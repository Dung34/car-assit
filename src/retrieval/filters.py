"""Xử lý SearchFilter dùng chung cho các retriever."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.core.errors import RetrievalError
from src.domain.catalog import same_model
from src.domain.documents import SearchFilter
from src.domain.tools import today_vn
from src.domain.versions import current_versions, in_years, sort_date, version_row

# Lấy từ chính SearchFilter để trường mới không bị bỏ qua âm thầm
_METADATA_FILTERS = tuple(
    name for name in SearchFilter.model_fields if name not in {"doc_ids", "as_of", "all_versions"}
)
DocumentCatalog = Mapping[str, Mapping[str, Any]]  # doc_id → metadata trong snapshot


def _matches(document: Mapping[str, Any], filters: SearchFilter) -> bool:
    """Tài liệu không ghi `model` là tài liệu chung, luôn được giữ; thiếu đời xe cũng được giữ.

    Tài liệu có `model` nhưng thiếu nhóm không lọt qua bộ lọc nhóm, tránh lẫn xe khác.
    Mục có thông tin phiên bản (`applies_to`, docs/DATA.md) lọc theo danh sách xe áp dụng.
    """
    if not (
        (filters.doc_type is None or document.get("doc_type") in filters.doc_type)
        and (filters.language is None or document.get("language") == filters.language)
    ):
        return False
    if document.get("scope"):
        return _applies(document, filters)
    model, year = document.get("model"), document.get("model_year")
    return (
        (filters.model is None or model is None or same_model(model, filters.model))
        and (filters.model_year is None or year is None or year == filters.model_year)
        and (
            filters.vehicle_group is None
            or model is None
            or document.get("vehicle_group") == filters.vehicle_group
        )
    )


def _applies(document: Mapping[str, Any], filters: SearchFilter) -> bool:
    """Xe/đời xe/nhóm xe phải cùng khớp một dòng applicability; scope shared áp dụng mọi xe."""
    if document.get("scope") != "vehicle":
        return True
    year = filters.model_year
    return any(
        (
            filters.model is None
            or any(
                same_model(name, filters.model)
                for name in (row["model_key"], row["name"], *row.get("aliases", []))
            )
        )
        and in_years(row, year)
        and (filters.vehicle_group is None or row.get("group") == filters.vehicle_group)
        for row in document["applies_to"]
    )


def allowed_doc_ids(
    filters: SearchFilter | None, documents: DocumentCatalog | None = None
) -> set[str] | None:
    """Tập doc_id được phép tìm; None nghĩa là không lọc.

    `doc_ids=[]` trả về tập rỗng (không cho tìm
    trong tài liệu nào → kết quả rỗng). Lọc metadata mà thiếu `documents` thì báo lỗi, vì bỏ qua
    bộ lọc sẽ làm lẫn tài liệu của xe khác. Danh mục có thông tin phiên bản thì chỉ giữ bản
    hiện hành tại `as_of` của mỗi family, trong số tài liệu khớp bộ lọc; `all_versions` giữ mọi
    bản approved đã có hiệu lực tại `as_of`.
    """
    explicit = None if filters is None or filters.doc_ids is None else set(filters.doc_ids)
    filtered = filters is not None and any(
        getattr(filters, name) is not None for name in _METADATA_FILTERS
    )
    if filtered and not documents:
        raise RetrievalError("Lọc metadata cần danh mục tài liệu của snapshot")
    versioned = bool(documents) and any(d.get("doc_family") for d in documents.values())
    if not filtered and not versioned:
        return explicit
    matched = {
        doc_id: doc for doc_id, doc in documents.items() if not filtered or _matches(doc, filters)
    }
    # Chỉ chọn phiên bản trong tài liệu đã đăng ký family; tài liệu chưa đăng ký giữ nguyên
    allowed = {doc_id for doc_id, doc in matched.items() if not doc.get("doc_family")}
    if versioned:
        as_of = (filters.as_of if filters else None) or today_vn()
        registered = [
            version_row(doc_id, doc) for doc_id, doc in matched.items() if doc.get("doc_family")
        ]
        if filters is not None and filters.all_versions:
            allowed |= {
                v["doc_id"]
                for v in registered
                if v["status"] == "approved" and (day := sort_date(v)) and day <= as_of
            }
        else:
            allowed |= current_versions(registered, as_of=as_of)
    return allowed if explicit is None else allowed & explicit
