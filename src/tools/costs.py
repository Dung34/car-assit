"""Phép tính tiền do code làm: phí lăn bánh, lịch trả góp. LLM chỉ lấy tham số và đọc kết quả.

Công thức trả góp và mặc định đặt ở đây để thay một chỗ khi có chính sách chính thức.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from src.domain.structured import FEE_TYPES

InstallmentMethod = Literal["declining_balance", "annuity"]
DEFAULT_METHOD: InstallmentMethod = "declining_balance"
# Mức TNDS (NĐ 67/2023) và giá dịch vụ đăng kiểm (QĐ 1838/QĐ-BXD) ghi chưa gồm VAT; các khoản
# còn lại là thuế, phí, lệ phí nhà nước, không chịu VAT.
VAT_RATE = Decimal("0.10")
VAT_FEE_TYPES = frozenset({"compulsory_insurance_1y", "inspection_fee"})
# Loại xe tính phí (khóa vehicle_class của fee_rules) suy từ nhóm xe trong catalog; mẫu nào khác
# nhóm của nó thì ghi ở VEHICLE_CLASS_BY_MODEL. Nguồn và cách chia: reviewed/fees/SOURCES.md.
VEHICLE_CLASS_BY_GROUP = {"MPV": "passenger_6_9", "PICKUP": "pickup", "VAN": "cargo_van"}
VEHICLE_CLASS_BY_MODEL = {"VF 9": "passenger_6_9"}  # SUV 6–7 chỗ
DEFAULT_VEHICLE_CLASS = "passenger_lt6"
METHOD_LABELS = {
    "declining_balance": "gốc chia đều, lãi tính trên dư nợ giảm dần",
    "annuity": "trả đều mỗi kỳ (gốc + lãi bằng nhau)",
}


def vnd(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def vehicle_class_for(model: str, group: str | None) -> str:
    return VEHICLE_CLASS_BY_MODEL.get(model) or VEHICLE_CLASS_BY_GROUP.get(
        group or "", DEFAULT_VEHICLE_CLASS
    )


def on_road_items(base_price: int, fees: list[dict], province: str) -> dict:
    """Từng khoản phí từ `fee_rules` đã lọc theo ngày, vùng và loại xe.

    Trả {"items", "used", "not_included"} hoặc {"conflict": fee_type, "rows"}. Khoản không có dòng
    nguồn, hoặc có điều kiện chưa xét được, nằm trong `not_included` (không tự điền số).
    """
    items, used, not_included = [], [], []
    for fee_type in FEE_TYPES:
        matching = [r for r in fees if r["fee_type"] == fee_type]
        specific = [r for r in matching if r["region"] == province]
        matching = specific or matching
        if not matching or any(r["condition"] for r in matching):
            not_included.append(fee_type)
            continue
        values = {(r["calc"], str(r["rate"]), r["amount_vnd"]) for r in matching}
        if len(values) > 1:
            return {"conflict": fee_type, "rows": matching}
        row = matching[0]
        amount = (
            row["amount_vnd"]
            if row["calc"] == "fixed_vnd"
            else vnd(Decimal(base_price) * Decimal(row["rate"]))
        )
        if fee_type in VAT_FEE_TYPES:  # văn bản ghi chưa VAT → số phải trả gồm VAT
            amount = vnd(Decimal(amount) * (1 + VAT_RATE))
        used.append(row)
        items.append({"fee_type": fee_type, "amount_vnd": amount, "row": row})
    return {"items": items, "used": used, "not_included": not_included}


def installment_schedule(
    principal_vnd: int, term_months: int, annual_rate_percent: Decimal, method: InstallmentMethod
) -> dict:
    """Lịch trả từng tháng. Làm tròn từng kỳ tới đồng; kỳ cuối trả nốt phần gốc còn lại."""
    rate = Decimal(annual_rate_percent) / Decimal(100) / Decimal(12)
    balance = Decimal(principal_vnd)
    rows = []
    if method == "annuity":
        payment = (
            Decimal(principal_vnd) / term_months
            if rate == 0
            else Decimal(principal_vnd) * rate / (1 - (1 + rate) ** -term_months)
        )
    else:
        fixed_principal = Decimal(principal_vnd) / term_months
    for month in range(1, term_months + 1):
        interest = vnd(balance * rate)
        if month == term_months:
            principal = vnd(balance)
        elif method == "annuity":
            principal = vnd(payment) - interest
        else:
            principal = vnd(fixed_principal)
        balance -= principal
        rows.append(
            {
                "month": month,
                "principal_vnd": principal,
                "interest_vnd": interest,
                "payment_vnd": principal + interest,
                "balance_vnd": vnd(balance),
            }
        )
    total_interest = sum(r["interest_vnd"] for r in rows)
    return {
        "schedule": rows,
        "summary": {
            "first_payment_vnd": rows[0]["payment_vnd"],
            "last_payment_vnd": rows[-1]["payment_vnd"],
            "total_interest_vnd": total_interest,
            "total_paid_vnd": principal_vnd + total_interest,
        },
    }
