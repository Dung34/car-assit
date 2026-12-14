"""Hàm thuần cho tool xe: xác định phiên bản/đời xe, chọn giá theo ngày, gom thông số, so sánh.

Nhận các dòng đã truy vấn (`VehicleQueries`), không đọc DB; test bằng fixture.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal

from src.domain.catalog import name_key
from src.domain.versions import day
from src.tools.common import resolve_line


def select_prices(rows, at, dates):
    """Giá có hiệu lực theo đúng loại ngày (`date_basis`).

    Trả (rows, status, missing_date_fields)."""
    dates = dates.model_dump()
    missing, selected = set(), []
    for row in rows:
        basis = row["date_basis"]
        when = at if basis == "unspecified" else dates.get(basis)
        if when is None:
            missing.add(basis)
            continue
        if day(row["valid_from"]) <= when and (
            row["valid_to"] is None or when <= day(row["valid_to"])
        ):
            selected.append(row)
    # Chỉ thay thông báo mở trong cùng điều kiện, loại ngày và nhóm lựa chọn.
    newest = {}
    for row in selected:
        if row["valid_to"] is None:
            key = (row["date_basis"], row["condition"], row["choice_group"])
            newest[key] = max(newest.get(key, day(row["valid_from"])), day(row["valid_from"]))
    selected = [
        r
        for r in selected
        if r["valid_to"] is not None
        or day(r["valid_from"]) == newest[(r["date_basis"], r["condition"], r["choice_group"])]
    ]
    different = len({r["list_price_vnd"] for r in selected}) > 1
    choice = (
        bool(selected)
        and all(r["choice_group"] for r in selected)
        and len({r["choice_group"] for r in selected}) == 1
    )
    status = "need_info" if missing else "conflict" if different and not choice else "ok"
    return selected, status, sorted(missing)


def unique_versions(versions: list[dict]) -> dict[str, dict]:
    """version_key → dòng đầu tiên; cùng phiên bản có thể nằm ở nhiều batch."""
    out = {}
    for row in versions:
        out.setdefault(row["version_key"], row)
    return out


def lines_of(versions: list[dict]) -> dict[str, str]:
    return {v["line_key"]: v["line_name"] for v in versions if v.get("line_key")}


_VERSION_STOPWORDS = {"vinfast", "ban", "phien"}  # "bản Eco", "phiên bản Plus"


def _words(value: str) -> set[str]:
    return {name_key(w) for w in re.split(r"[\s()/,_-]+", value) if name_key(w)}


def match_version(value: str, versions: list[dict]) -> dict | None:
    """Phiên bản khớp duy nhất trong các phiên bản của MỘT mẫu (không tìm sang mẫu khác).

    Khớp nguyên tên trước; không có thì khớp theo từ, để tên ngắn như "Eco", "Plus" hay
    "1 cầu" nhận được tên đầy đủ "VinFast VF 6 Eco". Nhiều phiên bản cùng khớp thì None.
    """
    key = name_key(value)

    def names(row):
        return (
            row["version_key"],
            row["version_name"],
            f"{row['model']} {row['version_name']}",
            *row["aliases"],
        )

    hits = {row["version_key"]: row for row in versions if key in {name_key(x) for x in names(row)}}
    wanted = _words(value) - _VERSION_STOPWORDS
    if not hits and wanted:
        hits = {
            row["version_key"]: row
            for row in versions
            if wanted <= set().union(*(_words(x) for x in names(row)))
        }
    return next(iter(hits.values())) if len(hits) == 1 else None


def line_from_name(value: str, all_lines: list[dict]) -> tuple[str, str] | None:
    """Tên đời xe đúng một (mẫu, đời): "VF 5 All New" → ("VF 5", "vf-5-all-new")."""
    key = name_key(value)
    hits = {
        (row["model"], row["line_key"])
        for row in all_lines
        if key in (name_key(row["line_name"]), name_key(row["line_key"]))
    }
    return next(iter(hits)) if len(hits) == 1 else None


def pick_line(
    typed_model: str, model: str, line: str | None, version: dict | None, lines: dict[str, str]
) -> tuple[str | None, str | None]:
    """(line_key, trường còn thiếu). Mẫu nhiều đời mà không xác định được đời thì hỏi lại.

    Chỉ suy đời từ tên gõ khi khác tên mẫu ("VF 8 All New" ≠ "VF 8"): "VF 8" vừa là tên mẫu
    vừa là tên đời cũ nên không tự chọn.
    """
    if version is not None:
        return version.get("line_key"), None
    if line:
        found = resolve_line(line, lines)
        return (found, None) if found or not lines else (None, "line")
    if name_key(typed_model) != name_key(model):
        found = resolve_line(typed_model, lines)
        if found:
            return found, None
    if len(lines) > 1:
        return None, "line"
    return next(iter(lines), None), None


def spec_items(rows: list[dict], version_key: str | None) -> list[dict]:
    """Gom thông số theo (thuộc tính, biến thể, chu trình, phiên bản).

    Hỏi một phiên bản: dòng của phiên bản đó + dòng cấp mẫu không gắn biến thể; dòng cấp mẫu
    có biến thể (vd. pin SDI chưa có trong bảng giá) thuộc cấu hình khác nên bỏ. Dòng cấp phiên
    bản thay dòng cấp mẫu ở đúng thuộc tính/biến thể/chu trình. Hỏi cả mẫu: giữ mọi dòng, mỗi
    nhóm ghi `version_key`. Giá trị khác nhau trong một nhóm giữ cả hai làm conflict."""
    if version_key:
        rows = [
            r
            for r in rows
            if r["version_key"] == version_key
            or (r["version_key"] is None and r["variant"] is None)
        ]
    specific = {
        (r["attribute"], r["variant"], r["test_cycle"])
        for r in rows
        if version_key and r["version_key"] == version_key
    }
    rows = [
        r
        for r in rows
        if r["version_key"] is not None
        or (r["attribute"], r["variant"], r["test_cycle"]) not in specific
    ]
    grouped: dict[tuple, list[dict]] = {}
    for row in rows:
        key = (row["attribute"], row["variant"], row["test_cycle"], row["version_key"])
        grouped.setdefault(key, []).append(row)
    out = []
    for (attribute, variant, cycle, key), values in sorted(
        grouped.items(), key=lambda x: str(x[0])
    ):
        distinct = {
            json.dumps([r["value_num"], r["value_text"], r["value_list"], r["unit"]], default=str)
            for r in values
        }
        out.append(
            {
                "attribute": attribute,
                "variant": variant,
                "test_cycle": cycle,
                "level": "version" if key else "model",
                "version_key": key,
                "unit": values[0]["unit"],
                "values": [
                    r["value_num"]
                    if r["value_num"] is not None
                    else (r["value_text"] if r["value_text"] is not None else r["value_list"])
                    for r in values
                ],
                "conflict": len(distinct) > 1,
                "from_image": any(r["from_image"] for r in values),
                "rows": values,
            }
        )
    return out


def compare(vehicles: list[dict], include: list[str]) -> dict:
    """Chênh lệch giữa các xe, so với xe đầu tiên; do code tính, LLM chỉ đọc lại."""
    out: dict = {}
    label = [v["line_name"] or v["model"] for v in vehicles]
    if "prices" in include:
        rows = []
        for name, v in zip(label, vehicles, strict=True):
            prices = [p["list_price_vnd"] for ver in v["versions"] for p in ver["prices"]]
            rows.append(
                {
                    "vehicle": name,
                    "min_vnd": min(prices, default=None),
                    "max_vnd": max(prices, default=None),
                }
            )
        base = rows[0]["min_vnd"]
        for row in rows:
            row["min_diff_vs_first_vnd"] = (
                row["min_vnd"] - base if row["min_vnd"] is not None and base is not None else None
            )
        out["prices"] = rows
    if "colors" in include:
        out["colors"] = [
            {
                "vehicle": name,
                "count": len(v["colors"]),
                "advanced_surcharge_vnd": max(
                    (c["surcharge_vnd"] or 0 for c in v["colors"]), default=0
                )
                or None,
            }
            for name, v in zip(label, vehicles, strict=True)
        ]
    if "specs" in include:
        out["specs"] = _compare_specs(label, vehicles)
    return out


def _compare_specs(label: list[str], vehicles: list[dict]) -> list[dict]:
    """Chỉ so khi mọi xe có đúng một giá trị số, cùng đơn vị và cùng chu trình đo."""
    keys = {(s["attribute"], s["variant"]) for v in vehicles for s in v["specs"]}
    out = []
    for attribute, variant in sorted(keys, key=str):
        found = [
            next(
                (s for s in v["specs"] if (s["attribute"], s["variant"]) == (attribute, variant)),
                None,
            )
            for v in vehicles
        ]
        reason = None
        if any(s is None for s in found):
            reason = "thiếu ở ít nhất một xe"
        elif len({s["unit"] for s in found}) > 1:
            reason = "khác đơn vị"
        elif len({s["test_cycle"] for s in found}) > 1:
            reason = "khác chu trình đo"
        elif any(s["conflict"] or len(s["values"]) != 1 for s in found):
            reason = "nguồn ghi nhiều giá trị"
        elif not all(isinstance(s["values"][0], int | float | Decimal) for s in found):
            reason = "không phải số"
        row = {"attribute": attribute, "variant": variant, "comparable": reason is None}
        if reason:
            row["reason"] = reason
        else:
            base = found[0]["values"][0]
            row["unit"] = found[0]["unit"]
            row["values"] = [
                {"vehicle": name, "value": s["values"][0], "diff_vs_first": s["values"][0] - base}
                for name, s in zip(label, found, strict=True)
            ]
        out.append(row)
    return out
