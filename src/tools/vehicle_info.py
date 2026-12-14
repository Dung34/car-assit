"""Tra thông tin xe và lọc xe theo nhu cầu; đọc DB qua `ctx.queries` (SQL có WHERE theo snapshot).

`get_vehicle_info` gộp giá, màu, ưu đãi, mô tả, thông số theo `include`. Mẫu nhiều đời mà người dùng
chưa nêu đời thì hỏi lại (need_info), không tự chọn đời.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.catalog import name_key
from src.domain.tools import ToolResult
from src.tools.common import (
    day,
    in_scope,
    model_for,
    need,
    no_data,
    row_source,
    row_sources,
)
from src.tools.vehicles import (
    compare,
    line_from_name,
    lines_of,
    match_version,
    pick_line,
    select_prices,
    spec_items,
    unique_versions,
)

DESCRIBED = ["exterior", "interior", "safety", "performance"]
DEALER_NOTE = "Mô tả theo trang đại lý; trang bị có thể khác theo phiên bản"
# Trần độ dài mô tả mỗi lần gọi (mọi xe, mọi mục): giữ kết quả tool đủ nhỏ cho lượt LLM sau.
FEATURES_MAX_CHARS = 4000
SECTION_MIN_CHARS = 800


def clip_paragraphs(paragraphs: list[str], limit: int) -> tuple[list[str], int]:
    """Giữ nguyên đoạn đến khi chạm `limit` ký tự; đoạn đầu dài quá thì cắt. Trả (đoạn, số bỏ)."""
    kept, used = [], 0
    for text in paragraphs:
        if used + len(text) > limit:
            if not kept:
                kept.append(text[: max(limit - 1, 1)] + "…")
            break
        kept.append(text)
        used += len(text)
    return kept, len(paragraphs) - len(kept)


@dataclass
class Vehicle:
    model: str
    line_key: str | None
    line_name: str | None
    versions: dict[str, dict]  # version_key → dòng, đã lọc theo đời (và phiên bản nếu có)


def resolve_vehicles(refs, ctx) -> list[Vehicle] | ToolResult:
    """Xác định (mẫu, đời, phiên bản) cho từng xe; gom mọi chỗ thiếu vào một need_info."""
    queries, snapshot = ctx.queries, ctx.snapshot_id
    missing, choices, out = [], {}, []
    all_lines = None
    for i, ref in enumerate(refs):
        field = f"vehicles[{i}]" if len(refs) > 1 else "vehicle"
        model, line_hint = model_for(ref.model, ctx), ref.line
        if model is None:
            all_lines = queries.lines(snapshot) if all_lines is None else all_lines
            hit = line_from_name(ref.model, all_lines)
            if hit and model_for(hit[0], ctx):
                model = model_for(hit[0], ctx)
                line_hint = line_hint or ref.model
        if model is None:
            missing.append(f"{field}.model")
            choices[f"{field}.model"] = [v["model"] for v in ctx.catalog]
            continue
        versions = in_scope(queries.versions(snapshot, model), ctx)
        lines = lines_of(versions)
        version = None
        if ref.version:
            version = match_version(ref.version, versions)
            if version is None:
                missing.append(f"{field}.version")
                choices[f"{field}.version"] = sorted({v["version_name"] for v in versions})
                continue
        line, gap = pick_line(ref.model, model, line_hint, version, lines)
        if gap:
            missing.append(f"{field}.{gap}")
            choices[f"{field}.{gap}"] = sorted(lines.values())
            continue
        selected = [
            v
            for v in versions
            if (line is None or v.get("line_key") == line)
            and (version is None or v["version_key"] == version["version_key"])
        ]
        out.append(Vehicle(model, line, lines.get(line), unique_versions(selected)))
    if missing:
        return need(*missing, result={"choices": choices})
    return out


def _prices(vehicle, ctx, at, date_context):
    """(versions output, price rows dùng, missing date fields, conflict)."""
    rows = in_scope(ctx.queries.prices(ctx.snapshot_id, list(vehicle.versions)), ctx)
    output, used, missing, conflict = [], [], set(), False
    for key, version in vehicle.versions.items():
        selected, status, needed = select_prices(
            [r for r in rows if r["version_key"] == key], at, date_context
        )
        missing.update(needed)
        conflict |= status == "conflict"
        used.extend(selected)
        output.append(
            {
                "version_key": key,
                "version_name": version["version_name"],
                "prices": [
                    {
                        "list_price_vnd": r["list_price_vnd"],
                        "vat_included": r["vat_included"],
                        "valid_from": r["valid_from"],
                        "valid_to": r["valid_to"],
                        "date_basis": r["date_basis"],
                        "condition": r["condition"],
                        "choice_group": r["choice_group"],
                        "ref": row_source(r, "prices").ref,
                    }
                    for r in selected
                ],
            }
        )
    return output, used, missing, conflict


def get_vehicle_info(args, ctx):
    if ctx.snapshot_id is None:
        return no_data("Chưa phát hành snapshot dữ liệu bảng")
    at = ctx.as_of
    resolved = resolve_vehicles(args.vehicles, ctx)
    if isinstance(resolved, ToolResult):
        return resolved
    queries, snapshot, include = ctx.queries, ctx.snapshot_id, set(args.include)
    wanted_sections = list(args.sections) or DESCRIBED
    per_section = max(
        SECTION_MIN_CHARS, FEATURES_MAX_CHARS // (len(resolved) * len(wanted_sections))
    )
    vehicles, sources, warnings, missing, conflict = [], [], set(), set(), False
    for vehicle in resolved:
        item = {
            "model": vehicle.model,
            "line_key": vehicle.line_key,
            "line_name": vehicle.line_name,
            "versions": [],
            "colors": [],
            "promotions": [],
            "features": {},
            "specs": [],
        }
        if "prices" in include:
            output, used, needed, has_conflict = _prices(vehicle, ctx, at, args.date_context)
            item["versions"] = output
            sources += row_sources(used, "prices")
            missing |= needed
            conflict |= has_conflict
        if "colors" in include:
            rows = in_scope(queries.colors(snapshot, vehicle.model, vehicle.line_key), ctx)
            item["colors"] = [
                {
                    "color_group": r["color_group"],
                    "color_name": r["color_name"],
                    "hex": r["hex"],
                    "surcharge_vnd": r["surcharge_vnd"],
                    "ref": row_source(r, "colors").ref,
                }
                for r in rows
            ]
            sources += row_sources(rows, "colors")
            if any(r["color_name"] is None for r in rows):
                warnings.add("Nguồn chỉ có mã màu/ảnh mẫu, không có tên màu; không tự đặt tên màu")
        if "promotions" in include:
            rows = in_scope(queries.promotions(snapshot, vehicle.model, vehicle.line_key, at), ctx)
            item["promotions"] = [
                {
                    "title": r["title"],
                    "benefit_type": r["benefit_type"],
                    "percent": r["percent"],
                    "amount_vnd": r["amount_vnd"],
                    "up_to": r["up_to"],
                    "eligibility": r["eligibility"] or None,
                    "valid_from": r["valid_from"],
                    "valid_to": r["valid_to"],
                    "ref": row_source(r, "promotions").ref,
                }
                for r in rows
            ]
            sources += row_sources(rows, "promotions")
            if rows:
                warnings.add(
                    "Không tự trừ ưu đãi vào giá: 'giảm tới' là mức tối đa, ưu đãi có điều kiện"
                )
            if any(r["valid_to"] is None for r in rows):
                warnings.add(
                    "Ưu đãi không ghi hạn kết thúc: có thể là ưu đãi dài hạn, "
                    "cần xác nhận với đại lý"
                )
        if "features" in include:
            rows = in_scope(
                queries.sections(snapshot, vehicle.model, vehicle.line_key, wanted_sections), ctx
            )
            if not rows:
                rows = in_scope(
                    queries.sections(snapshot, vehicle.model, vehicle.line_key, ["overview"]), ctx
                )
                if rows:
                    warnings.add(
                        f"{vehicle.line_name or vehicle.model}: chỉ có mục tổng quan, "
                        "chưa tách nội/ngoại thất"
                    )
            for section in dict.fromkeys(r["section"] for r in rows):
                part = [r for r in rows if r["section"] == section]
                paragraphs, omitted = clip_paragraphs([r["text"] for r in part], per_section)
                item["features"][section] = {
                    "ref": row_source(part[0], "vehicle_sections").ref,
                    "paragraphs": paragraphs,
                }
                if omitted:
                    item["features"][section]["omitted_paragraphs"] = omitted
                    warnings.add(
                        "Mô tả đã rút gọn (omitted_paragraphs); hỏi riêng một mục để xem đủ hơn"
                    )
                sources.append(row_source(part[0], "vehicle_sections"))
            if rows:
                warnings.add(DEALER_NOTE)
        if "specs" in include:
            rows = in_scope(
                queries.specs(snapshot, vehicle.model, list(vehicle.versions), args.attributes), ctx
            )
            only = next(iter(vehicle.versions)) if len(vehicle.versions) == 1 else None
            if only and any(r["version_key"] is None and r["variant"] for r in rows):
                warnings.add(
                    "Có thông số theo biến thể chưa gắn phiên bản đang bán (vd. pin khác); "
                    "bỏ trống version để xem cả mẫu"
                )
            for spec in spec_items(rows, only):
                spec_rows = spec.pop("rows")
                spec["refs"] = [row_source(r, "specs").ref for r in spec_rows]
                item["specs"].append(spec)
                sources += row_sources(spec_rows, "specs")
            if args.attributes:
                found = {s["attribute"] for s in item["specs"]}
                item["missing_attributes"] = sorted(set(args.attributes) - found)
            if any(s["test_cycle"] for s in item["specs"]):
                warnings.add("Chỉ so sánh quãng đường khi cùng test_cycle")
        vehicles.append(item)
    if missing:
        return need(*sorted(missing))
    has_data = any(
        any(v["prices"] for v in item["versions"])
        or item["colors"]
        or item["promotions"]
        or item["features"]
        or item["specs"]
        for item in vehicles
    )
    if not has_data:
        return no_data("Chưa có dữ liệu bảng cho xe và nhóm thông tin được hỏi")
    result = {"vehicles": vehicles, "assumptions": [f"dữ liệu tại ngày {at.isoformat()}"]}
    if len(vehicles) > 1:
        result["comparison"] = compare(vehicles, list(include))
    return ToolResult(
        status="conflict" if conflict else "ok",
        result=result,
        sources=list({s.ref: s for s in sources}.values()),
        warnings=sorted(warnings),
    )


SPEC_FILTERS = {"seats": "seats_min", "range_km": "range_km_min"}  # thuộc tính specs ↔ đối số


@dataclass
class SpecFilter:
    limits: dict  # thuộc tính có dữ liệu → ngưỡng tối thiểu
    unsupported: list[str]  # tiêu chí chưa có dòng specs nào: không lọc, chỉ cảnh báo
    passing: dict[str, dict]  # phiên bản đạt → {thuộc tính: giá trị}
    names: dict[str, tuple[str, str]]  # phiên bản đạt → (mẫu, tên phiên bản)
    unknown: list[str]  # mẫu chưa có phiên bản nào đủ dữ liệu: liệt kê riêng, không loại im lặng
    used: list[dict]  # dòng specs đã dùng để so (nguồn)
    test_cycle: str | None


def _versions_meeting(args, ctx, models) -> SpecFilter:
    """Lọc phiên bản theo `seats_min`/`range_km_min` trên bảng specs.

    Dòng của phiên bản thay dòng cấp mẫu. Quãng đường chỉ so trong một chu trình: chu trình có
    nhiều mẫu nhất; mẫu chỉ có chu trình khác thành `unknown`.
    """
    wanted = {a: getattr(args, f) for a, f in SPEC_FILTERS.items() if getattr(args, f) is not None}
    rows = in_scope(ctx.queries.version_specs(ctx.snapshot_id, models, list(wanted)), ctx)
    have = {r["attribute"] for r in rows}
    limits = {a: m for a, m in wanted.items() if a in have}
    cycle = None
    if "range_km" in limits:
        cover: dict = {}
        for r in rows:
            if r["attribute"] == "range_km":
                cover.setdefault(r["test_cycle"], set()).add(r["model"])
        cycle = max(sorted(cover, key=str), key=lambda c: len(cover[c]))
        rows = [r for r in rows if r["attribute"] != "range_km" or r["test_cycle"] == cycle]
    # (phiên bản, thuộc tính) → dòng: ưu tiên dòng của phiên bản, rồi giá trị lớn nhất
    best: dict[tuple, dict] = {}
    for r in rows:
        key = (r["for_version"], r["attribute"])
        old = best.get(key)
        if old is None or (r["version_key"] is not None, r["value_num"]) > (
            old["version_key"] is not None,
            old["value_num"],
        ):
            best[key] = r
    by_version: dict[str, dict] = {}
    for (version, attribute), r in best.items():
        by_version.setdefault(version, {})[attribute] = r
    passing, names, used, known = {}, {}, [], set()
    for version, attrs in by_version.items():
        if not limits.keys() <= attrs.keys():
            continue
        first = next(iter(attrs.values()))
        known.add(first["model"])
        if all(attrs[a]["value_num"] >= m for a, m in limits.items()):
            passing[version] = {a: attrs[a]["value_num"] for a in limits}
            names[version] = (first["model"], first["version_name"])
            used += [attrs[a] for a in limits]
    return SpecFilter(
        limits=limits,
        unsupported=[SPEC_FILTERS[a] for a in wanted if a not in have],
        passing=passing,
        names=names,
        unknown=sorted(set(models) - known) if limits else [],
        used=used,
        test_cycle=cycle,
    )


def filter_vehicles(args, ctx):
    if ctx.snapshot_id is None:
        return no_data("Chưa phát hành snapshot dữ liệu bảng")
    at = ctx.as_of
    catalog = ctx.catalog
    groups = sorted({v["group"] for v in catalog})
    if args.group and name_key(args.group) not in {name_key(g) for g in groups}:
        return need("group", result={"groups": groups})
    models = [
        v["model"]
        for v in catalog
        if not args.group or name_key(v["group"]) == name_key(args.group)
    ]
    spec = (
        _versions_meeting(args, ctx, models)
        if any(getattr(args, field) is not None for field in SPEC_FILTERS.values())
        else None
    )
    rows = in_scope(
        ctx.queries.cheapest_prices(
            ctx.snapshot_id,
            at,
            models,
            args.budget_min_vnd,
            args.budget_max_vnd,
            list(spec.passing) if spec and spec.limits else None,
        ),
        ctx,
    )
    group_of = {v["model"]: v["group"] for v in catalog}
    priced = {
        r["model"] for r in in_scope(ctx.queries.cheapest_prices(ctx.snapshot_id, at, models), ctx)
    }
    assumptions = [f"giá niêm yết thấp nhất đang hiệu lực tại {day(at).isoformat()}"]
    warnings = ["Danh mục không xác nhận xe đang bán; có giá không đồng nghĩa còn hàng"]
    if spec and spec.unsupported:
        warnings.append("Chưa có bảng thông số để lọc theo: " + ", ".join(spec.unsupported))
    if spec and spec.unknown:
        warnings.append(
            "Chưa có dữ liệu thông số, chưa xác định đạt hay không: " + ", ".join(spec.unknown)
        )
    if spec and spec.limits:
        assumptions.append("lọc theo phiên bản: mẫu đạt nếu có ít nhất một phiên bản đạt")
    if spec and spec.test_cycle:
        assumptions.append(f"quãng đường so theo chu trình {spec.test_cycle}")
    vehicles = []
    for r in rows:
        item = {
            "model": r["model"],
            "group": group_of.get(r["model"]),
            "line_name": r["line_name"],
            "from_price_vnd": r["list_price_vnd"],
            "version_name": r["version_name"],
            "vat_included": r["vat_included"],
            "ref": row_source(r, "prices").ref,
        }
        if spec and spec.limits:
            item["specs"] = spec.passing[r["version_key"]]
            item["matching_versions"] = sorted(
                name for model, name in spec.names.values() if model == r["model"]
            )
        vehicles.append(item)
    return ToolResult(
        status="ok" if rows else "no_data",
        result={
            "vehicles": vehicles,
            "without_price": sorted(set(models) - priced),
            "unsupported_criteria": spec.unsupported if spec else [],
            "unknown_specs": spec.unknown if spec else [],
            "assumptions": assumptions,
        },
        sources=row_sources(rows, "prices") + (row_sources(spec.used, "specs") if spec else []),
        warnings=warnings,
    )
