"""Luật chọn phiên bản tài liệu duy nhất (docs/DATA.md mục 4).

1. Chỉ xét phiên bản approved có applicability khớp xe/đời xe được hỏi (scope shared/regulation
   áp dụng mọi xe).
2. sort_date = effective_date ?? published_date ?? retrieved_at.
3. Bỏ bản có sort_date > as_of.
4. Mỗi family giữ bản có sort_date lớn nhất. Không hỏi đời xe thì xét bản ghi đời mới nhất trước
   (sổ tay my2026 thắng my2025 dù bản 2025 thu thập sau), rồi mới tới sort_date.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime


def day(value) -> date | None:
    """date/datetime/chuỗi ISO → date; None giữ None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def in_years(row: Mapping, year: int | None) -> bool:
    """Đời xe `year` nằm trong khoảng áp dụng của một dòng applies_to (biên mở khi None)."""
    return year is None or (
        (row["model_year_from"] is None or row["model_year_from"] <= year)
        and (row["model_year_to"] is None or year <= row["model_year_to"])
    )


def sort_date(version: Mapping) -> date | None:
    """Ngày dùng để chọn bản hiện hành; None khi mục không có ngày nào (không được chọn)."""
    for field in ("effective_date", "published_date", "retrieved_at"):
        value = version.get(field)
        if value is not None:
            return day(value)
    return None


def version_row(doc_id: str, document: Mapping) -> dict:
    """Mục danh mục (snapshot JSON, metadata tool) → dạng luật chọn cần.

    Mục chưa có thông tin phiên bản (snapshot/fixture cũ) được coi là bản approved duy nhất
    của family riêng, áp dụng mọi xe: giữ hành vi cũ thay vì loại tài liệu.
    """
    return {
        "doc_id": doc_id,
        "doc_family": document.get("doc_family") or doc_id,
        "scope": document.get("scope") or "shared",
        "status": document.get("status") or "approved",
        "applies_to": document.get("applies_to") or [],
        "effective_date": document.get("effective_date"),
        "published_date": document.get("published_date"),
        "retrieved_at": document.get("retrieved_at"),
    }


def applies(version: Mapping, model_key: str | None, model_year: int | None) -> bool:
    if model_key is None or version["scope"] != "vehicle":
        return True
    return any(
        row["model_key"] == model_key and in_years(row, model_year) for row in version["applies_to"]
    )


def newest_year(version: Mapping) -> int:
    """Đời mới nhất bản ghi rõ trong applies_to; 0 khi áp dụng mọi đời hoặc là tài liệu chung."""
    return max(
        (
            y
            for row in version["applies_to"]
            if (y := row["model_year_to"] or row["model_year_from"])
        ),
        default=0,
    )


def current_versions(
    versions: Iterable[Mapping],
    *,
    as_of: date,
    model_key: str | None = None,
    model_year: int | None = None,
) -> set[str]:
    """doc_id hiện hành tại `as_of` cho xe/đời xe đã cho (None = không lọc theo xe)."""
    newest: dict[str, tuple[int, date, str]] = {}
    for version in versions:
        if version["status"] != "approved" or not applies(version, model_key, model_year):
            continue
        day = sort_date(version)
        if day is None or day > as_of:
            continue
        family = version["doc_family"]
        key = (newest_year(version) if model_year is None else 0, day, version["doc_id"])
        if family not in newest or key > newest[family]:
            newest[family] = key
    return {key[-1] for key in newest.values()}


def current_anywhere(
    versions: Iterable[Mapping], *, as_of: date, model_years: Mapping[str, Iterable[int]]
) -> set[str]:
    """doc_id hiện hành cho ít nhất một xe/đời xe mà nó áp dụng (cho trang quản lý).

    `model_years`: model_key → các đời xe đã biết. Family nhiều đời (vd. sổ tay 2022 và 2024)
    có một bản hiện hành cho mỗi đời, không chỉ bản mới nhất của cả family.
    """
    versions = list(versions)
    current = current_versions(versions, as_of=as_of)
    for version in versions:
        if version["status"] != "approved" or version["scope"] != "vehicle":
            continue
        for model_key, year in targets(version, model_years):
            current |= current_versions(versions, as_of=as_of, model_key=model_key, model_year=year)
    return current


def targets(
    version: Mapping, model_years: Mapping[str, Iterable[int]]
) -> list[tuple[str | None, int | None]]:
    """(xe, đời) mà phiên bản áp dụng, theo các đời đã biết của xe (đời không rõ: None);
    family dùng chung: [(None, None)]."""
    if version["scope"] != "vehicle":
        return [(None, None)]
    return [
        (row["model_key"], year)
        for row in version["applies_to"]
        for year in [y for y in model_years.get(row["model_key"], ()) if in_years(row, y)] or [None]
    ]


def succession(
    version: Mapping,
    others: Iterable[Mapping],
    *,
    as_of: date,
    model_years: Mapping[str, Iterable[int]],
) -> tuple[list[str], list[str]]:
    """Bản hiện hành (trong `others`, cùng family) trên các xe/đời `version` áp dụng, chia hai:
    bản có ngày không sau `version` (duyệt thì bị thay) và bản mới hơn (duyệt vẫn không dùng)."""
    others = list(others)
    current = set()
    for model_key, year in targets(version, model_years):
        current |= current_versions(others, as_of=as_of, model_key=model_key, model_year=year)
    mine = sort_date(version)
    by_id = {r["doc_id"]: r for r in others}
    newer = {d for d in current if mine and sort_date(by_id[d]) > mine}
    return sorted(current - newer), sorted(newer)


def version_label(doc_id: str, document: Mapping) -> str | None:
    """Nhãn phiên bản cho kết quả tìm và trích dẫn: "bản my2022, hiệu lực 01/03/2022".

    Chỉ ghi ngày in trên tài liệu (hiệu lực, không có thì ban hành); ngày thu thập không phải ngày
    của tài liệu nên không ghi. Tài liệu chưa đăng ký family: None.
    """
    if not document.get("doc_family"):
        return None
    label = f"bản {document.get('version') or doc_id.partition('--')[2] or doc_id}"
    if effective := day(document.get("effective_date")):
        return f"{label}, hiệu lực {effective:%d/%m/%Y}"
    if published := day(document.get("published_date")):
        return f"{label}, ban hành {published:%d/%m/%Y}"
    return label
