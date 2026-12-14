"""Lăn bánh và trả góp: một xe, một phiên bản, một nhóm màu; mọi phép tính do `costs.py` làm.

Thiếu phiên bản, nhóm màu (khi đời xe có màu nâng cao), tỉnh hay lãi suất thì hỏi lại, không đoán.
Ưu đãi không bao giờ trừ vào giá.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.tools import ToolResult
from src.tools.common import in_scope, need, no_data, row_source, row_sources
from src.tools.costs import (
    DEFAULT_METHOD,
    METHOD_LABELS,
    VAT_RATE,
    installment_schedule,
    on_road_items,
    vehicle_class_for,
)
from src.tools.provinces import province_key
from src.tools.vehicle_info import resolve_vehicles
from src.tools.vehicles import select_prices

NO_PROMOTION = "Chưa trừ ưu đãi: ưu đãi có điều kiện, cần xác nhận với đại lý"


@dataclass
class Priced:
    model: str
    line_name: str | None
    version_key: str
    version_name: str
    price: dict  # dòng giá đã chọn
    surcharge_vnd: int
    surcharge_row: dict | None
    color_group: str

    @property
    def base_vnd(self) -> int:
        return self.price["list_price_vnd"] + self.surcharge_vnd


def _price_choice(rows, kind="prices"):
    return [
        {
            "condition": r["condition"],
            "price_vnd": r["list_price_vnd"],
            "ref": row_source(r, kind).ref,
        }
        for r in rows
    ]


def price_vehicle(args, ctx) -> Priced | ToolResult:
    """Xác định đúng một phiên bản + nhóm màu + một mức giá; thiếu gì thì need_info."""
    if ctx.snapshot_id is None:
        return no_data("Chưa phát hành snapshot dữ liệu bảng")
    resolved = resolve_vehicles([args], ctx)
    if isinstance(resolved, ToolResult):
        return resolved
    (vehicle,) = resolved
    at = ctx.as_of
    if len(vehicle.versions) != 1:
        rows = in_scope(ctx.queries.prices(ctx.snapshot_id, list(vehicle.versions)), ctx)
        return need(
            "vehicle.version",
            result={
                "choices": {
                    "vehicle.version": [
                        {
                            "version_name": v["version_name"],
                            "prices": _price_choice(
                                select_prices(
                                    [r for r in rows if r["version_key"] == k],
                                    at,
                                    args.date_context,
                                )[0]
                            ),
                        }
                        for k, v in vehicle.versions.items()
                    ]
                }
            },
        )
    ((key, version),) = vehicle.versions.items()
    colors = in_scope(ctx.queries.colors(ctx.snapshot_id, vehicle.model, vehicle.line_key), ctx)
    advanced = [c for c in colors if c["color_group"] == "advanced"]
    surcharge = max((c["surcharge_vnd"] or 0 for c in advanced), default=0)
    surcharge_row = next((c for c in advanced if c["surcharge_vnd"] == surcharge), None)
    color_group = args.color_group or ("basic" if not advanced else None)
    if color_group is None:
        return need(
            "vehicle.color_group",
            result={
                "choices": {
                    "vehicle.color_group": [
                        {"color_group": "basic", "surcharge_vnd": 0},
                        {"color_group": "advanced", "surcharge_vnd": surcharge or None},
                    ]
                }
            },
        )
    rows, status, missing = select_prices(
        in_scope(ctx.queries.prices(ctx.snapshot_id, [key]), ctx), at, args.date_context
    )
    if missing:
        return need(*missing)
    if status == "conflict":
        return ToolResult(
            status="conflict",
            result={"prices": _price_choice(rows)},
            sources=row_sources(rows, "prices"),
        )
    if not rows:
        return no_data("Không có giá hiệu lực theo ngày/điều kiện đã cung cấp")
    if args.policy_choice_ref:
        rows = [r for r in rows if row_source(r, "prices").ref == args.policy_choice_ref]
        if not rows:
            return need("policy_choice_ref")
    if len({r["list_price_vnd"] for r in rows}) > 1:
        return need("policy_choice_ref", result={"choices": _price_choice(rows)})
    is_advanced = color_group == "advanced"
    return Priced(
        model=vehicle.model,
        line_name=vehicle.line_name,
        version_key=key,
        version_name=version["version_name"],
        price=rows[0],
        surcharge_vnd=surcharge if is_advanced else 0,
        surcharge_row=surcharge_row if is_advanced else None,
        color_group=color_group,
    )


def _vehicle_result(priced: Priced) -> dict:
    return {
        "model": priced.model,
        "line_name": priced.line_name,
        "version_key": priced.version_key,
        "version_name": priced.version_name,
        "color_group": priced.color_group,
        "list_price_vnd": priced.price["list_price_vnd"],
        "vat_included": priced.price["vat_included"],
        "price_ref": row_source(priced.price, "prices").ref,
        "color_surcharge_vnd": priced.surcharge_vnd,
        "color_surcharge_ref": row_source(priced.surcharge_row, "colors").ref
        if priced.surcharge_row
        else None,
        "vehicle_price_vnd": priced.base_vnd,
    }


def _vehicle_sources(priced: Priced):
    rows = [(priced.price, "prices")] + (
        [(priced.surcharge_row, "colors")] if priced.surcharge_row else []
    )
    return [row_source(r, kind) for r, kind in rows]


def estimate_on_road_cost(args, ctx):
    priced = price_vehicle(args, ctx)
    if isinstance(priced, ToolResult):
        return priced
    if not args.province:
        return need("province")
    province = province_key(args.province)
    if province is None:
        return need("province")
    at = ctx.as_of
    fees = in_scope(ctx.queries.fee_rules(ctx.snapshot_id, [province, "*"], at), ctx)
    classes = sorted({r["vehicle_class"] for r in fees})
    vehicle_class = args.vehicle_class or (classes[0] if len(classes) == 1 else None)
    derived = vehicle_class is None and len(classes) > 1
    if derived:
        group = next((v["group"] for v in ctx.catalog if v["model"] == priced.model), None)
        vehicle_class = vehicle_class_for(priced.model, group)
    if len(classes) > 1 and vehicle_class not in classes:
        return need("vehicle_class", result={"choices": {"vehicle_class": classes}})
    fees = [r for r in fees if r["vehicle_class"] == vehicle_class]
    computed = on_road_items(priced.base_vnd, fees, province)
    if "conflict" in computed:
        return ToolResult(
            status="conflict",
            result={"fee_type": computed["conflict"]},
            sources=row_sources(computed["rows"], "fee_rules"),
        )
    not_included = computed["not_included"] + (
        ["vat"] if priced.price["vat_included"] is not True else []
    )
    items = [
        {
            "fee_type": i["fee_type"],
            "amount_vnd": i["amount_vnd"],
            "ref": row_source(i["row"], "fee_rules").ref,
        }
        for i in computed["items"]
    ]
    assumptions = [
        f"tính tại ngày {at.isoformat()}",
        "phí tính trên giá xe gồm phụ phí màu",
        f"mọi số tiền đã bao gồm VAT (TNDS và giá dịch vụ đăng kiểm cộng {VAT_RATE:.0%} VAT so "
        "với mức văn bản ghi chưa VAT)",
    ]
    if derived:
        assumptions.append(f"loại xe tính phí {vehicle_class}, suy từ mẫu/nhóm xe")
    warnings = [NO_PROMOTION]
    if not_included:
        warnings.append(
            "Chưa có nguồn cho các khoản not_included; chưa phải chi phí lăn bánh đầy đủ"
        )
    return ToolResult(
        status="ok",
        result={
            "vehicle": _vehicle_result(priced),
            "province": province,
            "vehicle_class": vehicle_class,
            "items": items,
            "not_included": not_included,
            "total_known_vnd": priced.base_vnd + sum(i["amount_vnd"] for i in items),
            "complete": not not_included,
            "assumptions": assumptions,
        },
        sources=_vehicle_sources(priced) + row_sources(computed["used"], "fee_rules"),
        warnings=warnings,
    )


def estimate_installment(args, ctx):
    priced = price_vehicle(args, ctx)
    if isinstance(priced, ToolResult):
        return priced
    missing = [
        name
        for name, value in (
            ("down_payment", args.down_payment_percent or args.down_payment_vnd),
            ("term_months", args.term_months),
            ("annual_interest_rate_percent", args.annual_interest_rate_percent),
        )
        if value is None
    ]
    if missing:
        return need(*missing)
    price = priced.base_vnd
    down = (
        args.down_payment_vnd
        if args.down_payment_vnd is not None
        else int(price * args.down_payment_percent / 100)
    )
    if down >= price:
        return need("down_payment", result={"vehicle_price_vnd": price})
    method = args.method or DEFAULT_METHOD
    plan = installment_schedule(
        price - down, args.term_months, args.annual_interest_rate_percent, method
    )
    assumptions = [f"cách tính: {METHOD_LABELS[method]}"]
    if args.method is None:
        assumptions[0] += " (mặc định)"
    return ToolResult(
        status="ok",
        result={
            "vehicle": _vehicle_result(priced),
            "down_payment_vnd": down,
            "loan_vnd": price - down,
            "term_months": args.term_months,
            "annual_interest_rate_percent": args.annual_interest_rate_percent,
            "method": method,
            **plan,
            "assumptions": assumptions,
        },
        sources=_vehicle_sources(priced),
        warnings=[
            "Ước tính theo lãi suất người dùng nhập, không phải tư vấn vay",
            "Chưa gồm phí lăn bánh, bảo hiểm khoản vay và phí khác của ngân hàng",
            NO_PROMOTION,
        ],
    )
