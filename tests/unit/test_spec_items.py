from decimal import Decimal

from src.tools.vehicles import spec_items


def spec(attribute, value, *, variant=None, version_key=None, row_id=None):
    return {
        "row_id": row_id or f"{attribute}-{variant}-{version_key}",
        "attribute": attribute,
        "variant": variant,
        "test_cycle": None,
        "version_key": version_key,
        "value_num": Decimal(value),
        "value_text": None,
        "value_list": None,
        "unit": "kg",
        "from_image": False,
    }


ROWS = [
    spec("length", 4750),
    spec("curb_weight", 2455, variant="ECO; Pin CATL", version_key="eco-catl"),
    spec("curb_weight", 2520, variant="PLUS; Pin CATL", version_key="plus-catl"),
    spec("curb_weight", 2540, variant="ECO; Pin SDI"),  # bảng giá không có bản SDI
]


def values(items):
    return {(i["attribute"], i["variant"], i["version_key"]): i["values"] for i in items}


def test_version_query_keeps_own_rows_and_general_rows_only():
    found = values(spec_items(ROWS, "eco-catl"))

    assert found == {
        ("length", None, None): [Decimal(4750)],
        ("curb_weight", "ECO; Pin CATL", "eco-catl"): [Decimal(2455)],
    }


def test_model_query_keeps_every_version_and_variant():
    items = spec_items(ROWS, None)
    found = values(items)

    assert found[("curb_weight", "ECO; Pin CATL", "eco-catl")] == [Decimal(2455)]
    assert found[("curb_weight", "PLUS; Pin CATL", "plus-catl")] == [Decimal(2520)]
    assert found[("curb_weight", "ECO; Pin SDI", None)] == [Decimal(2540)]
    assert {i["level"] for i in items if i["version_key"]} == {"version"}


def test_version_row_overrides_model_row_of_same_attribute_and_variant():
    rows = [spec("payload", 450), spec("payload", 500, version_key="eco-catl")]

    found = values(spec_items(rows, "eco-catl"))

    assert found == {("payload", None, "eco-catl"): [Decimal(500)]}
