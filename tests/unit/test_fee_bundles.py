"""Bundle fee_rules trong data/reviewed/fees hợp lệ và tính đúng qua tool lăn bánh."""

from pathlib import Path

import pytest
import yaml

from src.domain.sources import official_uri
from src.domain.structured import ReviewedBundle
from src.tools.costs import on_road_items

# Số trả về đã gồm VAT: TNDS và giá dịch vụ đăng kiểm cộng 10% so với mức văn bản (chưa VAT).
# Xe mới miễn kiểm định lần đầu: giá cấp giấy + tem 54.500 (QĐ 1838) và lệ phí giấy 40.000 (TT 156).
INSPECTION = {"inspection_fee": 59_950, "inspection_certificate_fee": 40_000}
FEES = Path(__file__).resolve().parents[2] / "data" / "reviewed" / "fees"


def bundles():
    return [
        ReviewedBundle.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        for path in sorted(FEES.glob("*.yaml"))
    ]


def rows(vehicle_class: str, province: str) -> list[dict]:
    return [
        rule.model_dump(mode="python")
        for bundle in bundles()
        for rule in bundle.fee_rules
        if rule.vehicle_class == vehicle_class and rule.region in {province, "*"}
    ]


def test_bundles_cite_government_portal():
    loaded = bundles()
    assert len(loaded) == 6
    for bundle in loaded:
        for rule in bundle.fee_rules:
            assert official_uri(rule.source_locator, government=True)
            assert rule.condition == ""  # điều kiện tách bằng vehicle_class/region


@pytest.mark.parametrize(
    ("vehicle_class", "province", "expected"),
    [
        (
            "passenger_lt6",
            "hanoi",
            {
                "registration_tax": 0,
                "plate_fee": 14_000_000,
                "road_maintenance_fee_1y": 1_560_000,
                "compulsory_insurance_1y": 480_700,
                **INSPECTION,
            },
        ),
        (
            "passenger_6_9",
            "danang",
            {
                "registration_tax": 0,
                "plate_fee": 140_000,
                "road_maintenance_fee_1y": 1_560_000,
                "compulsory_insurance_1y": 873_400,
                **INSPECTION,
            },
        ),
        (
            "cargo_van",
            "hcmc",
            {
                "registration_tax": 0,
                "plate_fee": 350_000,
                "road_maintenance_fee_1y": 2_160_000,
                "compulsory_insurance_1y": 938_300,
                **INSPECTION,
            },
        ),
    ],
)
def test_on_road_items_from_bundles(vehicle_class, province, expected):
    result = on_road_items(898_000_000, rows(vehicle_class, province), province)

    assert {item["fee_type"]: item["amount_vnd"] for item in result["items"]} == expected
    assert result["not_included"] == []


def test_pickup_road_fee_uses_truck_row_by_team_decision():
    # NĐ 364/2025 không ghi riêng pick-up; team chốt tạm xếp hàng xe tải dưới 4.000 kg.
    result = on_road_items(800_000_000, rows("pickup", "hanoi"), "hanoi")
    amounts = {item["fee_type"]: item["amount_vnd"] for item in result["items"]}

    assert amounts["road_maintenance_fee_1y"] == 2_160_000
    assert amounts["plate_fee"] == 14_000_000


@pytest.mark.parametrize(
    ("model", "group", "expected"),
    [
        ("VF 8", "SUV", "passenger_lt6"),
        ("VF 9", "SUV", "passenger_6_9"),
        ("Limo Green", "MPV", "passenger_6_9"),
        ("VF Wild", "PICKUP", "pickup"),
        ("VF EC VAN", "VAN", "cargo_van"),
        ("VF 3", "MINICAR", "passenger_lt6"),
    ],
)
def test_vehicle_class_matches_bundle_classes(model, group, expected):
    from src.tools.costs import vehicle_class_for

    classes = {rule.vehicle_class for bundle in bundles() for rule in bundle.fee_rules}
    assert vehicle_class_for(model, group) == expected
    assert expected in classes
