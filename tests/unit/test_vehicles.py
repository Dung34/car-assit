import json
from pathlib import Path

from src.agent.vehicles import detect_model_year, detect_models
from src.domain.catalog import vehicle_names

CATALOG = Path(__file__).parents[1] / "fixtures" / "contract" / "catalog.json"
NAMES = {
    "VF 3": ["VF 3", "VF3"],
    "VF 6": ["VF 6", "VF6"],
    "Lạc Hồng 900 LX": ["Lạc Hồng 900 LX", "Lạc Hồng"],
    "VF e34": ["VF e34", "e34"],
}


def test_aliases_spacing_case_and_accents():
    assert detect_models(["con vf3 nhà em"], NAMES) == ["VF 3"]
    assert detect_models(["xe VF-6 bản Plus"], NAMES) == ["VF 6"]
    assert detect_models(["lac hong co gi hay"], NAMES) == ["Lạc Hồng 900 LX"]
    assert detect_models(["E34 sạc bao lâu"], NAMES) == ["VF e34"]


def test_order_of_appearance_and_no_partial_match():
    assert detect_models(["So sánh VF 6 với VF 3"], NAMES) == ["VF 6", "VF 3"]
    assert detect_models(["mã vf35", "avf 3", "pin 59,6 kWh"], NAMES) == []


def test_names_from_snapshot_catalog():
    names = vehicle_names(json.loads(CATALOG.read_text(encoding="utf-8"))["vehicles"])
    assert names["VF 3"] == ["VF 3", "VF3"]
    assert detect_models(["Xe tôi là VF3"], names) == ["VF 3"]


def test_name_inside_longer_name_of_another_model_is_not_counted():
    names = {"VF 8": ["VF 8", "VF8"], "VF 8 thế hệ mới": ["VF 8 thế hệ mới", "VF 8 All New"]}
    assert detect_models(["VF 8 All New giá bao nhiêu"], names) == ["VF 8 thế hệ mới"]
    assert detect_models(["vf 8 the he moi"], names) == ["VF 8 thế hệ mới"]
    assert detect_models(["VF8 2022"], names) == ["VF 8"]
    assert detect_models(["So sánh VF 8 với VF 8 thế hệ mới"], names) == ["VF 8", "VF 8 thế hệ mới"]


def test_model_year_written_by_the_user():
    assert detect_model_year("VF3 2024 thay lốp", NAMES) == 2024
    assert detect_model_year("xe đời 2022", NAMES) == 2022
    assert detect_model_year("vf 6 model year 2025", NAMES) == 2025
    assert detect_model_year("MY2023 VF 6", NAMES) == 2023
    # Năm mua không phải đời xe; hai đời khác nhau thì để LLM chọn từng lần tìm
    assert detect_model_year("VF 3 mua năm 2022 còn bảo hành?", NAMES) is None
    assert detect_model_year("VF 3 2022 khác VF 3 2024 gì", NAMES) is None
