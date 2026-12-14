"""Bảo dưỡng: tính bằng code từ dòng đã duyệt, đọc SQL qua `ctx.queries`."""

from src.domain.tools import ToolResult
from src.tools.common import current_facts, model_for, need, no_data, row_source, row_sources

_KINDS = ("milestone", "interval", "once", "note")
_INTERVAL_COLUMNS = ("first_km", "first_months", "every_km", "every_months")


def _cycles(actual: int | None, repeat: int | None) -> int:
    return actual // repeat + 2 if actual is not None and repeat else 1


def _shift(mark: int | None, repeat: int | None, cycle: int) -> int | None:
    if not cycle:
        return mark
    return mark + cycle * repeat if mark is not None and repeat else None


def _next_due(actual: int | None, first: int | None, every: int | None) -> int | None:
    """Lần làm kế tiếp sau `actual`; mốc đầu tiên là `first` nếu có, sau đó mỗi `every`."""
    if actual is None:
        return None
    if first is not None and actual < first:
        return first
    if every is None:
        return None
    base = first or 0
    return base + ((actual - base) // every + 1) * every


def _ref(r):
    return row_source(r, "maintenance_items").ref


def _items(values):
    return [
        {
            "item": r["item"],
            "action": r["action"],
            "raw_value": r["raw_value"],
            "condition": r["condition"],
            "ref": _ref(r),
        }
        for r in values
    ]


def _milestone(pair):
    return {"milestone_km": pair[0], "milestone_months": pair[1]} if pair else None


def _order(pair):
    return tuple(v if v is not None else float("inf") for v in pair)


def _overview(model, by_kind, schedule, severe):
    """Không có km/tháng: các mốc của bảng kèm hạng mục thay thế, chu kỳ riêng, một lần, ghi chú."""
    groups = {}
    for r in by_kind["milestone"]:
        groups.setdefault((r["milestone_km"], r["milestone_months"]), []).append(r)
    replaced = [r for rows in groups.values() for r in rows if r["action"] == "replace"]
    used = replaced + by_kind["interval"] + by_kind["once"] + by_kind["note"]
    result = {
        "model": model,
        "milestones": [
            _milestone(pair)
            | {
                "replace": _items([r for r in groups[pair] if r["action"] == "replace"]),
                "inspect_count": sum(r["action"] == "inspect" for r in groups[pair]),
            }
            for pair in sorted(groups, key=_order)
        ],
        "intervals": [
            {k: r[k] for k in ("item", "action", "condition", *_INTERVAL_COLUMNS)}
            | {"ref": _ref(r)}
            for r in by_kind["interval"]
        ],
        "once": [
            {k: r[k] for k in ("item", "action", "at_km", "at_months")} | {"ref": _ref(r)}
            for r in by_kind["once"]
        ],
        "notes": _items(by_kind["note"]),
        "repeat": {
            "km": schedule.get("repeat_km"),
            "months": schedule.get("repeat_months"),
            "raw": schedule["repeat_raw"],
        }
        if schedule.get("repeat_raw")
        else None,
    }
    return ToolResult(
        status="ok",
        result=result,
        sources=row_sources(used, "maintenance_items"),
        warnings=["Có quy tắc riêng cho điều kiện vận hành khắc nghiệt"] if severe else [],
    )


def maintenance_schedule(args, ctx):
    if args.model is None:
        return need("model")
    model = model_for(args.model, ctx)
    if model is None:
        return need("model")
    rows, all_schedules = current_facts(ctx, model, "maintenance_items", "maintenance_schedules")
    if not rows:
        return no_data("Chưa có lịch bảo dưỡng được duyệt cho mẫu này")
    keys = {r["schedule_key"] for r in rows}
    schedules = [s for s in all_schedules if s["schedule_key"] in keys]
    if len(keys) > 1 or len(schedules) > 1:
        return ToolResult(
            status="conflict",
            result={"model": model, "schedules": sorted(keys)},
            sources=row_sources(rows, "maintenance_items"),
            warnings=["Có nhiều lịch bảo dưỡng đã duyệt cho mẫu này; cần chọn một"],
        )
    schedule = schedules[0] if schedules else {}
    repeat_km, repeat_months = schedule.get("repeat_km"), schedule.get("repeat_months")
    km_now, months_now = args.odometer_km, args.months_in_use
    by_kind = {kind: [r for r in rows if r["rule_kind"] == kind] for kind in _KINDS}
    severe = any(r["condition"] == "severe" for r in rows)
    if km_now is None and months_now is None:
        return _overview(model, by_kind, schedule, severe)
    cycles = max(_cycles(km_now, repeat_km), _cycles(months_now, repeat_months))
    groups = {}
    for cycle in range(cycles):
        for row in by_kind["milestone"]:
            pair = (
                _shift(row["milestone_km"], repeat_km, cycle),
                _shift(row["milestone_months"], repeat_months, cycle),
            )
            if pair != (None, None):
                groups.setdefault(pair, []).append(row)
    ordered = sorted(groups, key=_order)
    reached, pending, due_now, ambiguous = [], [], [], []
    for km, months in ordered:
        dimensions = [(km_now, km), (months_now, months)]
        known = [
            (actual, mark) for actual, mark in dimensions if actual is not None and mark is not None
        ]
        missing_dimension = any(actual is None and mark is not None for actual, mark in dimensions)
        if any(actual >= mark for actual, mark in known):
            reached.append((km, months))
            if any(actual == mark for actual, mark in known):
                due_now.append((km, months))
        elif known:
            pending.append((km, months))
            if missing_dimension:
                ambiguous.append((km, months))
        else:
            ambiguous.append((km, months))
    target = pending[0] if pending else None
    chosen = groups[target] if target else []
    used = chosen + [r for pair in due_now for r in groups[pair]] + by_kind["note"]
    intervals = []
    for r in by_kind["interval"]:
        next_km = _next_due(km_now, r["first_km"], r["every_km"])
        next_months = _next_due(months_now, r["first_months"], r["every_months"])
        uses_km = r["every_km"] is not None or r["first_km"] is not None
        uses_months = r["every_months"] is not None or r["first_months"] is not None
        if (uses_km and km_now is None) or (uses_months and months_now is None):
            ambiguous.append(("interval", r["row_id"]))
        if next_km is None and next_months is None:
            continue
        intervals.append(
            {
                "item": r["item"],
                "action": r["action"],
                "condition": r["condition"],
                "every_km": r["every_km"],
                "every_months": r["every_months"],
                "next_km": next_km,
                "next_months": next_months,
                "ref": _ref(r),
            }
        )
        used.append(r)
    once = []
    for r in by_kind["once"]:
        marks = [(km_now, r["at_km"]), (months_now, r["at_months"])]
        known = [
            (actual, mark) for actual, mark in marks if actual is not None and mark is not None
        ]
        once.append(
            {
                "item": r["item"],
                "action": r["action"],
                "at_km": r["at_km"],
                "at_months": r["at_months"],
                "done": any(actual >= mark for actual, mark in known) if known else None,
                "ref": _ref(r),
            }
        )
    used += by_kind["once"]
    result = {
        "model": model,
        "next": _milestone(target),
        "replace": _items([r for r in chosen if r["action"] == "replace"]),
        "inspect": _items([r for r in chosen if r["action"] == "inspect"]),
        "intervals": intervals,
        "once": once,
        "notes": _items(by_kind["note"]),
        "last_reached": _milestone(reached[-1] if reached else None),
        "due_now": [_milestone(pair) | {"items": _items(groups[pair])} for pair in due_now],
        "repeat": {"km": repeat_km, "months": repeat_months, "raw": schedule["repeat_raw"]}
        if schedule.get("repeat_raw")
        else None,
        "partial": bool(ambiguous),
    }
    found = target or due_now or intervals or once
    return ToolResult(
        status="ok" if found else "need_info" if ambiguous else "no_data",
        result=result,
        sources=row_sources(used, "maintenance_items"),
        missing_fields=(["months_in_use"] if months_now is None else ["odometer_km"])
        if ambiguous
        else [],
        warnings=[
            "Không biết lịch sử bảo dưỡng nên không kết luận quá hạn",
            *(["Thiếu một chiều km/tháng; mốc dựa trên dữ kiện hiện có"] if ambiguous else []),
            *(
                ["Đã tới/vượt mốc cuối; không ngoại suy ngoài lịch chính thức"]
                if target is None
                and not due_now
                and not ambiguous
                and repeat_km is None
                and repeat_months is None
                else []
            ),
            *(["Có quy tắc riêng cho điều kiện vận hành khắc nghiệt"] if severe else []),
        ],
    )
