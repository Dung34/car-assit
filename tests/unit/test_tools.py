"""Nghiệp vụ tất định của các tool: không dùng LLM, DB hoặc dữ liệu thật."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.core.errors import RetrievalError
from src.domain.documents import SearchFilter
from src.domain.structured import (
    FEE_TYPES,
    MaintenanceItem,
    ReviewedBundle,
    Spec,
    WarrantyRule,
)
from src.domain.tools import tool_parameters
from tests.unit.fakes import load_retrieved
from tests.unit.tool_fixtures import context, registry, row

VF9_ECO = {"model": "VF 9", "version": "vf9eco"}


def call(name, args, ctx=None, **kwargs):
    return registry(**kwargs).call(name, args, ctx or context())


def test_historical_deposit_price_is_not_hidden_by_newer_announcement_in_same_family():
    ctx = context()
    docs = ctx.queries.docs
    for doc_id, effective in (("old-price", "2026-01-01"), ("new-price", "2026-08-01")):
        docs[doc_id] = dict(
            docs["fx-source"], doc_id=doc_id, doc_family="price-policy", effective_date=effective
        )
    old = dict(
        ctx.queries.facts["prices"][0],
        doc_id="old-price",
        date_basis="deposit_date",
        valid_to=date(2026, 7, 31),
    )
    new = dict(
        old,
        row_id="new-price-row",
        doc_id="new-price",
        valid_from=date(2026, 8, 1),
        valid_to=None,
        list_price_vnd=200_000_000,
    )
    ctx.queries.facts["prices"] = [old, new]
    dates = {"deposit_date": "2026-02-01"}
    result = call("get_vehicle_info", {"vehicles": [VF9_ECO], "date_context": dates}, ctx)
    (version,) = result.result["vehicles"][0]["versions"]
    assert [p["list_price_vnd"] for p in version["prices"]] == [100_000_000]
    cost = call(
        "estimate_on_road_cost", VF9_ECO | {"province": "Hà Nội", "date_context": dates}, ctx
    )
    assert cost.status == "ok" and cost.result["vehicle"]["list_price_vnd"] == 100_000_000


def test_tools_schema_has_one_input_source():
    tools = registry().tools
    assert set(tools) == {
        "search_docs",
        "get_vehicle_info",
        "filter_vehicles",
        "estimate_on_road_cost",
        "estimate_installment",
        "find_location",
        "maintenance_schedule",
    }
    for tool in tools.values():
        assert tool.schema()["function"]["parameters"] == tool_parameters(tool.input_model)
    assert len(registry().schemas()) == 7


def test_provider_error_does_not_expose_raw_error_details_to_agent():
    class FailedRetriever:
        def search(self, *args):
            raise RetrievalError("provider-error-secret-value")

    error = call("search_docs", {"query": "fixture"}, retriever=FailedRetriever())
    assert error.code == "internal"
    assert "secret-value" not in error.message


def test_unknown_tool_invalid_json_extra_fields_and_negative_values_are_not_executed():
    assert call("execute_sql", {}).code == "invalid_input"
    assert call("filter_vehicles", "{").code == "invalid_input"
    assert call("filter_vehicles", {"admin": True}).code == "invalid_input"
    assert call("maintenance_schedule", {"odometer_km": -1}).code == "invalid_input"


def test_filter_vehicles_by_group_and_budget_and_missing_snapshot_is_no_data():
    ctx = context()
    result = call("filter_vehicles", {"group": "suv"}, ctx)
    assert [(v["model"], v["from_price_vnd"]) for v in result.result["vehicles"]] == [
        ("VF 9", 100_000_000)
    ]
    assert call("filter_vehicles", {"budget_max_vnd": 99_999_999}, ctx).status == "no_data"
    result = call("filter_vehicles", {"seats_min": 7}, ctx)
    assert result.result["unsupported_criteria"] == ["seats_min"]
    assert "VF 3" in result.result["without_price"]
    ctx.snapshot_id = None
    assert call("filter_vehicles", {}, ctx).status == "no_data"
    assert call("filter_vehicles", {"group": "unknown"}).missing_fields == ["group"]


def _spec_fixture():
    """VF 9 Eco (100tr) dùng quãng đường cấp mẫu 500 km; VF 9 Plus (120tr) có dòng riêng 450 km;
    VF 3 có giá nhưng chưa có thông số."""
    ctx = context()
    facts = ctx.queries.facts
    facts["vehicle_versions"] += [
        row("version", model="VF 9", version_key="vf9-plus", version_name="VF 9 Plus", aliases=[]),
        row("version", model="VF 3", version_key="vf3-base", version_name="VF 3", aliases=[]),
    ]
    for version, price in (("vf9-plus", 120_000_000), ("vf3-base", 50_000_000)):
        facts["prices"].append(
            dict(
                facts["prices"][0],
                row_id=f"price-{version}",
                version_key=version,
                list_price_vnd=price,
            )
        )
    facts["specs"].append(
        dict(
            facts["specs"][0],
            row_id="spec-plus",
            version_key="vf9-plus",
            value_num=Decimal("450"),
            raw_value="450",
        )
    )
    return ctx


def test_filter_vehicles_by_range_uses_version_rows_and_reports_cycle_and_unknown():
    ctx = _spec_fixture()
    result = call("filter_vehicles", {"range_km_min": 480}, ctx)
    (vf9,) = result.result["vehicles"]
    assert (vf9["version_name"], vf9["matching_versions"]) == ("VF 9 Eco", ["VF 9 Eco"])
    assert vf9["specs"] == {"range_km": Decimal("500")}
    assert "quãng đường so theo chu trình WLTP" in result.result["assumptions"]
    assert result.result["unknown_specs"] == ["VF 3"]  # Không loại im lặng
    assert any("VF 3" in w for w in result.warnings)
    assert any(s.ref.startswith("table:specs/") for s in result.sources)
    # Cả hai phiên bản đạt 400: lấy giá thấp nhất, ghi đủ phiên bản đạt
    (vf9,) = call("filter_vehicles", {"range_km_min": 400}, ctx).result["vehicles"]
    assert vf9["matching_versions"] == ["VF 9 Eco", "VF 9 Plus"]
    assert vf9["from_price_vnd"] == 100_000_000


def test_filter_vehicles_model_with_data_below_limit_is_excluded_not_unknown():
    result = call("filter_vehicles", {"range_km_min": 600}, _spec_fixture())
    assert result.status == "no_data"
    assert result.result["unknown_specs"] == ["VF 3"]


def test_filter_vehicles_without_spec_rows_does_not_filter():
    result = call("filter_vehicles", {"seats_min": 7, "range_km_min": 400}, _spec_fixture())
    assert result.result["unsupported_criteria"] == ["seats_min"]
    assert [v["model"] for v in result.result["vehicles"]] == ["VF 9"]  # range vẫn lọc


def test_vehicle_resolves_alias_falls_back_model_spec_and_keeps_cycle():
    result = call(
        "get_vehicle_info",
        {
            "vehicles": [{"model": "VF9", "version": "vf9eco"}],
            "include": ["specs"],
            "attributes": ["range_km", "battery_kwh"],
        },
    )
    assert result.status == "ok"
    vehicle = result.result["vehicles"][0]
    assert vehicle["model"] == "VF 9"
    assert vehicle["specs"][0]["test_cycle"] == "WLTP"
    assert vehicle["specs"][0]["values"] == [Decimal(500)]
    assert vehicle["missing_attributes"] == ["battery_kwh"]
    assert all(s.doc_id == "fx-source" for s in result.sources)


def test_tool_cannot_widen_model_filter_or_doc_ids():
    ctx = context(filters=SearchFilter(model="VF 3"))
    assert call("get_vehicle_info", {"vehicles": [{"model": "VF 9"}]}, ctx).status == "need_info"
    ctx = context(filters=SearchFilter(doc_ids=[]))
    assert call("get_vehicle_info", {"vehicles": [VF9_ECO]}, ctx).status == "need_info"
    assert call("filter_vehicles", {}, ctx).status == "no_data"


def test_price_date_basis_requires_the_actual_date_and_checks_expiry():
    ctx = context()
    price = ctx.queries.facts["prices"][0]
    price.update(date_basis="deposit_date", valid_to=date(2026, 3, 1))
    result = call("get_vehicle_info", {"vehicles": [VF9_ECO]}, ctx)
    assert result.missing_fields == ["deposit_date"]

    def prices(deposit):
        result = call(
            "get_vehicle_info",
            {"vehicles": [VF9_ECO], "date_context": {"deposit_date": deposit}},
            ctx,
        )
        return result.result["vehicles"][0]["versions"][0]["prices"] if result.result else []

    assert prices("2026-03-01")[0]["list_price_vnd"] == 100_000_000
    assert not prices("2026-03-02")


def test_conflicting_price_never_used_to_compute_cost():
    ctx = context()
    ctx.queries.facts["prices"].append(
        ctx.queries.facts["prices"][0]
        | {
            "row_id": "fx-price-other",
            "list_price_vnd": 120_000_000,
        }
    )
    result = call("estimate_on_road_cost", VF9_ECO | {"province": "hanoi"}, ctx)
    assert result.status == "conflict"
    assert "total_known_vnd" not in result.result
    assert len(result.sources) == 2


def test_policy_choice_is_distinct_from_conflict_and_can_be_selected():
    ctx = context()
    ctx.queries.facts["prices"][0]["choice_group"] = "fx-choice"
    ctx.queries.facts["prices"].append(
        ctx.queries.facts["prices"][0]
        | {
            "row_id": "fx-price-option",
            "list_price_vnd": 120_000_000,
            "condition": "Lựa chọn B",
        }
    )
    args = VF9_ECO | {"province": "hanoi"}
    result = call("estimate_on_road_cost", args, ctx)
    assert result.status == "need_info"
    assert result.missing_fields == ["policy_choice_ref"]
    choice = result.result["choices"][1]["ref"]
    result = call("estimate_on_road_cost", args | {"policy_choice_ref": choice}, ctx)
    assert result.result["vehicle"]["list_price_vnd"] == 120_000_000


def test_spec_conflict_is_kept_and_different_cycles_are_separate():
    ctx = context()
    original = ctx.queries.facts["specs"][0]
    ctx.queries.facts["specs"].extend(
        [
            original | {"row_id": "fx-spec-other", "value_num": Decimal(501)},
            original | {"row_id": "fx-spec-nedc", "value_num": Decimal(600), "test_cycle": "NEDC"},
        ]
    )
    result = call("get_vehicle_info", {"vehicles": [VF9_ECO], "include": ["specs"]}, ctx)
    specs = {r["test_cycle"]: r for r in result.result["vehicles"][0]["specs"]}
    assert specs["WLTP"]["conflict"] is True and len(specs["WLTP"]["values"]) == 2
    assert specs["NEDC"]["conflict"] is False


def test_maintenance_marks_due_now_and_does_not_extrapolate():
    args = {"model": "VF9", "odometer_km": 5000, "months_in_use": 2}
    result = call("maintenance_schedule", args)
    assert result.result["due_now"][0]["milestone_km"] == 5000
    assert result.result["next"]["milestone_km"] == 10000
    result = call("maintenance_schedule", args | {"odometer_km": 20000})
    assert result.status == "no_data"
    assert result.result["next"] is None


def test_maintenance_cites_only_rows_in_result():
    result = call("maintenance_schedule", {"model": "VF9", "odometer_km": 2000, "months_in_use": 2})
    assert result.result["next"]["milestone_km"] == 5000
    assert [s.ref for s in result.sources] == [result.result["inspect"][0]["ref"]]


def test_maintenance_without_km_or_months_lists_milestones():
    ctx = context()
    ctx.queries.facts["maintenance_items"] += [
        _rule(
            "lọc gió",
            rule_kind="milestone",
            action="replace",
            milestone_km=5000,
            milestone_months=6,
        ),
        _rule("dầu phanh", rule_kind="interval", action="replace", every_months=24),
    ]
    result = call("maintenance_schedule", {"model": "VF9"}, ctx)
    assert result.status == "ok"
    milestones = result.result["milestones"]
    assert [(m["milestone_km"], m["inspect_count"]) for m in milestones] == [
        (1000, 1),
        (5000, 1),
        (10000, 1),
    ]
    assert [i["item"] for i in milestones[1]["replace"]] == ["lọc gió"]
    assert result.result["intervals"][0]["every_months"] == 24
    cited = {s.ref for s in result.sources}
    assert cited == {milestones[1]["replace"][0]["ref"], result.result["intervals"][0]["ref"]}


def test_maintenance_missing_dimension_is_explicit():
    result = call("maintenance_schedule", {"model": "VF9", "odometer_km": 10})
    assert result.result["partial"] is True
    assert result.missing_fields == ["months_in_use"]


def _rule(kind, **values):
    columns = ("milestone", "every", "first", "at")
    base = {f"{c}_{d}": None for c in columns for d in ("km", "months")}
    defaults = dict(
        model="VF 9",
        schedule_key="VF 9",
        item=kind,
        item_group=None,
        equipped_only=False,
        condition="normal",
        raw_value="nguồn",
    )
    return row(kind, **(base | defaults | values))


def test_maintenance_repeats_cycle_only_when_schedule_says_so():
    ctx = context()
    ctx.queries.facts["maintenance_schedules"][0].update(
        repeat_km=10000, repeat_months=12, repeat_raw="Lặp lại mỗi 1 năm hoặc 10.000 km"
    )
    result = call("maintenance_schedule", {"model": "VF9", "odometer_km": 20000}, ctx)
    # Mốc 1.000/5.000/10.000 km dịch mỗi 10.000 km và 12 tháng: 20.000 là mốc 10.000 của chu kỳ 2
    assert result.result["due_now"][0]["milestone_km"] == 20000
    assert result.result["next"] == {"milestone_km": 21000, "milestone_months": 25}
    assert result.result["repeat"] == {
        "km": 10000,
        "months": 12,
        "raw": "Lặp lại mỗi 1 năm hoặc 10.000 km",
    }
    assert result.result["due_now"][0]["items"][0]["action"] == "inspect"


def test_maintenance_interval_first_then_every_and_once():
    ctx = context()
    ctx.queries.facts["maintenance_items"] += [
        _rule(
            "gear-oil",
            rule_kind="interval",
            action="replace",
            first_km=6000,
            first_months=6,
            every_km=45000,
            every_months=36,
        ),
        _rule("first-oil", rule_kind="once", action="replace", at_km=500),
    ]
    args = {"model": "VF9", "odometer_km": 3000, "months_in_use": 2}
    result = call("maintenance_schedule", args, ctx).result
    assert [(i["next_km"], i["next_months"]) for i in result["intervals"]] == [(6000, 6)]
    assert result["once"][0]["done"] is True
    later = call("maintenance_schedule", args | {"odometer_km": 7000, "months_in_use": 7}, ctx)
    assert [(i["next_km"], i["next_months"]) for i in later.result["intervals"]] == [(51000, 42)]
    only_km = call("maintenance_schedule", {"model": "VF9", "odometer_km": 3000}, ctx)
    assert only_km.result["partial"] and only_km.missing_fields == ["months_in_use"]


def test_maintenance_two_schedules_for_one_model_is_conflict():
    ctx = context()
    ctx.queries.facts["maintenance_items"].append(
        _rule(
            "other",
            schedule_key="VF 9 cũ",
            rule_kind="milestone",
            action="inspect",
            milestone_km=2000,
        )
    )
    result = call("maintenance_schedule", {"model": "VF9", "odometer_km": 10}, ctx)
    assert result.status == "conflict"


def test_maintenance_item_columns_must_match_rule_kind():
    good = {
        k: v
        for k, v in _rule("x", rule_kind="interval", action="replace", every_months=24).items()
        if k not in ("row_id", "batch_id", "doc_id")
    }
    MaintenanceItem.model_validate(good)
    with pytest.raises(ValidationError, match="chỉ dùng các cột"):
        MaintenanceItem.model_validate(good | {"milestone_km": 1000})
    with pytest.raises(ValidationError, match="cần một trong"):
        MaintenanceItem.model_validate(good | {"every_months": None})
    with pytest.raises(ValidationError, match="action note"):
        MaintenanceItem.model_validate(good | {"action": "note"})


def test_cost_partial_and_integer_rounding_region_priority():
    ctx = context()
    args = {"model": "VF 9", "version": "VF9Eco", "province": "Hà Nội"}
    result = call("estimate_on_road_cost", args, ctx)
    assert result.result["total_known_vnd"] == 100_000_000
    assert result.result["not_included"] == list(FEE_TYPES)
    for i, fee_type in enumerate(FEE_TYPES):
        ctx.queries.facts["fee_rules"].append(
            row(
                "fee" + str(i),
                fee_type=fee_type,
                region="*",
                vehicle_class="fx-class",
                calc="fixed_vnd",
                amount_vnd=i + 1,
                rate=None,
                valid_from=date(2020, 1, 1),
                valid_to=None,
                condition="",
            )
        )
    first = ctx.queries.facts["fee_rules"][0]
    ctx.queries.facts["fee_rules"].append(
        first
        | {
            "row_id": "fx-fee-local",
            "region": "hanoi",
            "calc": "rate_of_price",
            "amount_vnd": None,
            "rate": Decimal("0.000000015"),
        }
    )
    result = call("estimate_on_road_cost", args, ctx)
    assert result.result["complete"] is True
    assert result.result["items"][0]["amount_vnd"] == 2
    # Khoản đầu theo tỉnh = 2 (làm tròn), các khoản còn lại 2..len(FEE_TYPES). Số trả về đã gồm
    # VAT: TNDS 4 đ × 1,1 = 4,4 → 4; giá dịch vụ đăng kiểm 5 đ × 1,1 = 5,5 → 6.
    amounts = {i["fee_type"]: i["amount_vnd"] for i in result.result["items"]}
    assert amounts["compulsory_insurance_1y"] == 4 and amounts["inspection_fee"] == 6
    fees = 2 + sum(range(2, len(FEE_TYPES) + 1))
    assert result.result["total_known_vnd"] == 100_000_000 + fees + 1
    for vat in (None, False):
        ctx.queries.facts["prices"][0]["vat_included"] = vat
        partial = call("estimate_on_road_cost", args, ctx)
        assert partial.result["complete"] is False
        assert partial.result["not_included"] == ["vat"]


def test_search_uses_intersection_and_returns_original_chunks():
    hit = load_retrieved()[0]
    ctx = context(filters=SearchFilter(doc_ids=[hit.chunk.doc_id]))
    documents = {
        hit.chunk.doc_id: {
            "doc_id": hit.chunk.doc_id,
            "title": "Fixture",
            "model": "VF 8",
            "model_year": 2024,
            "doc_type": "manual",
            "language": "vi",
            "vehicle_group": "SUV",
            "source_uri": "https://example.test/manual",
            "retrieved_at": "2020-01-01T00:00:00Z",
        },
        "other-doc": {"doc_id": "other-doc", "title": "Khác", "model": "VF 8"},
    }
    seen = []

    def search(query, top_k, filters):
        seen.append(filters)
        return [hit]

    result = call(
        "search_docs",
        {"query": "fixture", "model": "VF 8"},
        ctx,
        retriever=SimpleNamespace(search=search),
        documents=documents,
    )
    assert result.result["hits"][0]["text"] == hit.chunk.text
    assert seen[0].doc_ids == [hit.chunk.doc_id]
    assert ctx.chunks[hit.chunk.chunk_id] == hit


def test_reviewed_input_types_reject_inconsistent_values():
    with pytest.raises(ValidationError):
        Spec(
            source_locator="p1",
            source_quote="x",
            model="VF 9",
            attribute="range_km",
            raw_value="500",
            value_num=500,
            value_text="500",
        )
    with pytest.raises(ValidationError):
        WarrantyRule(source_locator="p1", source_quote="x", model="VF 9", component_group="pin")
    with pytest.raises(ValidationError):
        ReviewedBundle(
            doc_id="fx",
            checksum_sha256="a" * 64,
            doc_family="fx",
            reviewed_by="test",
            extractor_version="v1",
            validity_review_status="rejected",
        )


def test_vinfastvn_bundle_keeps_list_price_only_and_dates_from_page():
    from src.domain.documents import Document
    from src.ingestion.facts.vinfastvn import vinfastvn_bundle

    doc = Document(
        doc_id="vinfastvn-vinfast-vf-3",
        title="VF 3",
        source_uri="https://vinfastvn.vn/vinfast-vf-3/",
        format="markdown",
        doc_type="vehicle_profile",
        model="VF 3",
        checksum_sha256="a" * 64,
        retrieved_at="2026-11-06T12:00:00+07:00",
    )
    page = {
        "retrieved_at": "2026-11-06T12:00:00+07:00",
        "page_date_modified": "2026-10-10T08:00:00+07:00",
        "price_notes": ["Giá trên đã bao gồm VAT"],
        "prices": [
            {"version": "VinFast VF3 Eco", "list_price": "285.000.000 VND", "promo_price": "1"},
            {"version": "VinFast VF3 Plus", "list_price": "", "promo_price": "2"},
        ],
    }
    bundle = vinfastvn_bundle(doc, page)
    assert [v.version_key for v in bundle.vehicle_versions] == ["vinfast-vf3-eco"]
    price = bundle.prices[0]
    assert (price.list_price_vnd, price.vat_included, str(price.valid_from)) == (
        285000000,
        True,
        "2026-10-10",
    )
    assert bundle.reviewed_by == "auto:vinfastvn-v4"
    assert bundle.colors == [] and bundle.promotions == []


def test_vinfastvn_colors_and_promotions_keep_only_what_page_states():
    from src.domain.documents import Document
    from src.ingestion.facts.vinfastvn import vinfastvn_bundle

    doc = Document(
        doc_id="vinfastvn-vinfast-vf-5",
        title="VF 5",
        source_uri="https://vinfastvn.vn/vinfast-vf-5/",
        format="markdown",
        doc_type="vehicle_profile",
        model="VF 5",
        checksum_sha256="a" * 64,
        retrieved_at="2026-11-06T12:00:00+07:00",
    )
    page = {
        "retrieved_at": "2026-11-06T12:00:00+07:00",
        "page_date_modified": "2026-10-11T00:00:44+07:00",
        "prices": [],
        "colors": [
            {
                "group": "basic",
                "index": 0,
                "label": "Màu cơ bản #dd3333",
                "hex": "#dd3333",
                "swatch_uri": None,
                "image_uri": "https://x/vf5-91.png",
                "group_label": "MÀU CƠ BẢN",
            },
            {
                "group": "advanced",
                "index": 3,
                "label": "Màu nâng cao",
                "hex": None,
                "swatch_uri": "https://x/111U.webp",
                "image_uri": "https://x/11.webp",
                "group_label": "MÀU NÂNG CAO + 8.000.000 VNĐ",
            },
        ],
        "promotions": [
            "🎯 ƯU ĐÃI VINFAST VF 5 MỚI NHẤT:",
            "Đặt cọc 15 triệu",
            "Miễn 100% thuế trước bạ",
            "Vì tương lai xanh giảm 9%",
            "Giảm tới 80 triệu VNĐ đối với khách hàng là chủ sở hữu đầu tiên của xe xăng VinFast",
            "Giảm 61 triệu đặt cọc sớm",
            "Ưu đãi riêng xin vui lòng liên hệ",
            "Sạc pin miễn phí 3 năm tại các trạm sạch V-GREEN tới hết 2/2029",
            "Bảo hành 7 năm hoặc 160.000km",
            "Tặng ngay gói phụ kiện (Liên hệ)",
        ],
    }
    bundle = vinfastvn_bundle(doc, page)
    basic, advanced = bundle.colors
    assert (basic.color_name, basic.hex, basic.surcharge_vnd) == (None, "#dd3333", None)
    assert (advanced.swatch_uri, advanced.surcharge_vnd) == ("https://x/111U.webp", 8_000_000)
    rows = {p.title: p for p in bundle.promotions}
    assert [p.benefit_type for p in bundle.promotions] == [
        "fee_waiver",
        "discount_percent",
        "discount_vnd",
        "discount_vnd",
        "free_service",
        "gift",
    ]
    first_owner = rows[page["promotions"][4]]
    assert (first_owner.amount_vnd, first_owner.up_to) == (80_000_000, True)
    assert first_owner.eligibility.startswith("khách hàng là chủ sở hữu")
    assert rows["Giảm 61 triệu đặt cọc sớm"].amount_vnd == 61_000_000
    assert rows["Vì tương lai xanh giảm 9%"].percent == 9
    # "tới hết 2/2029" là hạn quyền lợi, không phải hạn chương trình
    assert all(p.valid_to is None for p in bundle.promotions)
    assert {str(p.valid_from) for p in bundle.promotions} == {"2026-10-11"}


def test_color_and_promotion_models_reject_invalid_rows():
    from src.domain.structured import Promotion, VehicleColor

    source = {"source_locator": "x", "source_quote": "q"}
    with pytest.raises(ValidationError):
        VehicleColor(model="VF 5", color_group="basic", **source)
    with pytest.raises(ValidationError):
        Promotion(
            model="VF 5",
            title="t",
            benefit_type="discount_percent",
            valid_from="2026-01-01",
            **source,
        )
    with pytest.raises(ValidationError):
        Promotion(
            model="VF 5",
            title="t",
            benefit_type="discount_vnd",
            amount_vnd=1,
            percent=1,
            valid_from="2026-01-01",
            **source,
        )


def test_table_payload_for_llm_drops_empty_fields_but_keeps_zero_and_lists():
    from src.agent.messages import compact

    value = {"a": None, "b": "", "c": 0, "d": False, "e": [], "f": [{"g": None, "h": 1}]}
    assert compact(value) == {"c": 0, "d": False, "e": [], "f": [{"h": 1}]}


def test_search_serves_old_versions_only_when_asked():
    def version(published):
        return {
            "doc_family": "vf8-manual",
            "scope": "vehicle",
            "status": "approved",
            "published_date": published,
            "applies_to": [
                {
                    "model_key": "vf8",
                    "name": "VF 8",
                    "aliases": [],
                    "model_year_from": None,
                    "model_year_to": None,
                }
            ],
        }

    documents = {"m22": version("2022-03-01"), "m26": version("2026-01-10")}
    seen = []

    def search(query, top_k, filters):
        seen.append(set(filters.doc_ids))
        return []

    for all_versions in (False, True):
        call(
            "search_docs",
            {"query": "lốp", "model": "VF 8", "all_versions": all_versions},
            retriever=SimpleNamespace(search=search),
            documents=documents,
        )
    assert seen == [{"m26"}, {"m22", "m26"}]
