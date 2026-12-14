"""Phạm vi của agent: tool bảng tra được mọi mẫu (một mẫu thì điền `model` còn trống);
search_docs theo xe áp dụng của tài liệu."""

import json
from collections import Counter

from src.agent.calls import Scope, plan_call, plan_table
from src.core.config import AgentConfig


def plan(name, arguments, models):
    scope = Scope(user_models=models, with_docs=set(models), shared_ids=[], doc_types=[])
    return plan_table(name, arguments, Counter(), AgentConfig(), scope)


def test_single_user_model_fills_missing_model():
    result = plan("get_vehicle_info", {"vehicles": [{"line": "All New"}]}, ["VF 8"])
    assert result.error is None
    assert result.arguments["vehicles"] == [{"line": "All New", "model": "VF 8"}]
    assert plan("estimate_on_road_cost", {}, ["VF 5"]).arguments == {"model": "VF 5"}


def test_model_not_mentioned_by_user_is_allowed():
    # Tư vấn chọn xe: bot tra mẫu filter_vehicles gợi ý, người dùng chưa nêu
    result = plan("get_vehicle_info", {"vehicles": [{"model": "VF 6"}, {"model": "VF 7"}]}, [])
    assert result.error is None
    assert plan("estimate_installment", {"model": "VF 9"}, ["VF 8"]).arguments == {"model": "VF 9"}


def test_missing_model_not_filled_when_user_named_zero_or_several():
    assert plan("estimate_on_road_cost", {}, []).arguments == {}
    assert plan("estimate_on_road_cost", {}, ["VF 5", "VF 6"]).arguments == {}
    assert plan("filter_vehicles", {"group": "SUV"}, []).error is None
    assert plan("find_location", {"kinds": ["workshop"]}, []).error is None


def _vehicle(*names):
    return {
        "doc_type": "sales_policy",
        "scope": "vehicle",
        "applies_to": [{"model_key": n.lower(), "name": n} for n in names],
    }


DOCUMENTS = {
    "sales-2026-11": _vehicle("VF 3", "VF 7"),  # Tài liệu nhiều xe: cột model cũ là null
    "vf8-manual--my2026": _vehicle("VF 8") | {"doc_type": "manual", "model": "VF 8"},
    "warranty-policy": {"doc_type": "warranty", "scope": "shared"},
    "legacy-faq": {"doc_type": "faq"},  # Chưa đăng ký family, không ghi xe
}


def search(models, user_year=None, **arguments):
    scope = Scope.of(models, DOCUMENTS, user_year)
    arguments = json.dumps({"query": "giá", **arguments})
    return plan_call("search_docs", arguments, 1, Counter(), AgentConfig(), scope)


def test_multi_vehicle_documents_belong_to_their_vehicles_not_to_shared():
    assert search([]).filters.doc_ids == ["legacy-faq", "warranty-policy"]
    # Xe chỉ có tài liệu nhiều xe vẫn được tìm
    planned = search(["VF 7"])
    assert planned.error is None and planned.filters.model == "VF 7"
    assert search(["VF 9"]).error == "chưa có tài liệu cho mẫu VF 9"


def test_model_year_written_by_the_user_overrides_the_llm_and_old_versions_are_opt_in():
    planned = search(["VF 8"], 2022, model_year=2024)
    assert (planned.filters.model_year, planned.filters.all_versions) == (2022, False)
    assert planned.arguments == {"query": "giá", "model": "VF 8", "model_year": 2022}
    planned = search(["VF 8"], include_old_versions=True, model_year=2024)
    assert (planned.filters.model_year, planned.filters.all_versions) == (2024, True)
    assert search([], include_old_versions=True).filters.all_versions
    assert "đời xe" in search([], model_year=2022).error
