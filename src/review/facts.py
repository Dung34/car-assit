"""Nạp bundle dữ kiện đã duyệt (reviewed/, bundle của script) thành fact_batch."""

from __future__ import annotations

from src.domain.structured import FACT_MODELS, ReviewedBundle
from src.storage.repositories.facts import FactStore


def bundle_blockers(bundle: ReviewedBundle, catalog: list[dict]) -> list[str]:
    """Mẫu xe thuộc catalog, giá trỏ đúng phiên bản trong bundle."""
    known = {v["model"] for v in catalog}
    versions = {v.version_key for v in bundle.vehicle_versions}
    out = [
        f"{table} dòng {i + 1}: mẫu {row.model} không có trong catalog"
        for table in FACT_MODELS
        for i, row in enumerate(getattr(bundle, table))
        if getattr(row, "model", None) is not None and row.model not in known
    ]
    out += [
        f"prices dòng {i + 1}: phiên bản {p.version_key} không có trong bundle"
        for i, p in enumerate(bundle.prices)
        if p.version_key not in versions
    ]
    return out


def import_reviewed(
    store: FactStore, bundle: ReviewedBundle, catalog: list[dict], *, allow_synthetic=False
) -> str:
    """Kiểm tra mẫu xe, phiên bản rồi mới ghi fact_batch; trả batch_id."""
    if blockers := bundle_blockers(bundle, catalog):
        raise ValueError(f"{bundle.doc_id}: " + "; ".join(blockers[:5]))
    return store.import_bundle(bundle, allow_synthetic=allow_synthetic)
