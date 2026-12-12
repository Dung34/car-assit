"""Xử lý SearchFilter dùng chung cho các retriever."""

from __future__ import annotations

import logging

from src.domain.documents import SearchFilter

logger = logging.getLogger(__name__)

# Tuần 1 chỉ hỗ trợ doc_ids; các trường còn lại của SearchFilter dùng từ tuần 3
_UNSUPPORTED_FILTERS = ("doc_type", "model", "model_year", "language")


def allowed_doc_ids(filters: SearchFilter | None, method: str) -> set[str] | None:
    """Tập doc_id được phép tìm; None nghĩa là không lọc.

    Filter chưa hỗ trợ chỉ log warning, không raise. `doc_ids=[]` trả về tập rỗng
    (không cho tìm trong tài liệu nào → kết quả rỗng).
    """
    if filters is None:
        return None
    ignored = [f for f in _UNSUPPORTED_FILTERS if getattr(filters, f) is not None]
    if ignored:
        logger.warning("%s chưa hỗ trợ filter %s, bỏ qua", method, ignored)
    return None if filters.doc_ids is None else set(filters.doc_ids)
