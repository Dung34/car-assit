"""find_location: gần vị trí người dùng hoặc một khu vực; tâm khu vực ước lượng từ dữ liệu locator.

Store giả chỉ có tỉnh "Hà Nội" (mã 2483); SQL thật (vn_search_key, view tỉnh) kiểm ở integration.
"""

from datetime import UTC, datetime

from src.api.agent_service import location_cards
from src.domain.documents import SearchFilter
from src.tools.locations import UNAVAILABLE_CHARGING, area_term
from tests.unit.tool_fixtures import HANOI, FakeStore, context, registry

CAR = {"vehicle_segment": "car"}


def find(args, ctx=None, store=None):
    return registry(store=store).call("find_location", args, ctx or context())


def test_needs_area_or_near_me_and_vehicle_segment():
    assert find({"kinds": ["showroom"], "area": "Hà Nội"}).missing_fields == ["vehicle_segment"]
    assert find({"kinds": ["showroom"]} | CAR).missing_fields == ["area"]
    # Trạm đổi pin không cần nhóm xe
    assert find({"kinds": ["battery_swap"], "area": "Hà Nội"}).status == "ok"


def test_segment_cannot_escape_request_vehicle_filter():
    ctx = context(filters=SearchFilter(model="VF 9"))
    args = {"kinds": ["workshop"], "area": "Hà Nội", "vehicle_segment": "escooter"}
    assert find(args, ctx).status == "no_data"


def test_area_with_province_uses_term_inside_province_and_ranks_everywhere():
    store = FakeStore()
    ctx = context()
    result = find(
        {"kinds": ["showroom", "workshop"], "area": "Quận Cầu Giấy, Hà Nội"} | CAR, ctx, store
    )
    assert store.anchor_args == [("cau giay", "2483")]
    assert [args[0] for args in store.locations_args] == [["2471"], ["2473"]]
    codes, center, kwargs = store.locations_args[0]
    assert center == (HANOI["lat"], HANOI["lng"]) and kwargs["province_id"] is None
    assert result.result["area"] == {
        "basis": "area",
        "query": "Quận Cầu Giấy, Hà Nội",
        "province": "Hà Nội",
        "matched_points": 3,
    }
    item = result.result["locations"][0]
    assert item["distance_km"] == 1.2 and item["maps_url"].startswith(
        "https://www.google.com/maps/"
    )
    assert result.sources[0].kind == "locator"
    assert ctx.locations["showroom|" + item["ref"]]["distance_basis"] == "area"
    assert "workshop|" + item["ref"] in ctx.locations  # Cùng điểm, hai loại: hai thẻ


def test_province_only_lists_inside_province():
    store = FakeStore()
    result = find({"kinds": ["showroom"], "area": "TP Hà Nội"} | CAR, store=store)
    assert store.anchor_args == [(None, "2483")]
    assert store.locations_args[0][2]["province_id"] == "2483"
    assert result.result["area"]["basis"] == "province"


def test_term_in_several_provinces_asks_back_and_house_number_falls_back_to_street():
    split = [HANOI | {"points": 5}, {"province_id": "5072", "points": 5, "lat": 10.8, "lng": 106.7}]
    result = find({"kinds": ["showroom"], "area": "Nguyễn Trãi"} | CAR, store=FakeStore(split))
    assert result.missing_fields == ["area.province"]
    assert result.result["choices"]["area.province"] == ["Hà Nội", "Hồ Chí Minh"]

    class StreetOnly(FakeStore):
        def area_anchors(self, term, province_id, **kwargs):
            super().area_anchors(term, province_id)
            return [HANOI] if term == "hoang quoc viet" else []

    store = StreetOnly()
    assert (
        find({"kinds": ["showroom"], "area": "Số 455 Hoàng Quốc Việt"} | CAR, store=store).status
        == "ok"
    )
    assert [t for t, _ in store.anchor_args] == ["so 455 hoang quoc viet", "hoang quoc viet"]
    unknown = find({"kinds": ["showroom"], "area": "Times City"} | CAR, store=FakeStore([]))
    assert unknown.missing_fields == ["area"] and "Times City" in unknown.result["hint"]


def test_near_me_asks_for_browser_location_then_uses_it():
    ctx = context()
    result = find({"kinds": ["charging"], "near_me": True} | CAR, ctx)
    assert result.missing_fields == ["user_location"] and ctx.location_requested
    store = FakeStore()
    ctx = context(user_location=(21.0, 105.8))
    result = find({"kinds": ["charging"], "near_me": True} | CAR, ctx, store)
    _, center, kwargs = store.locations_args[0]
    assert center == (21.0, 105.8) and kwargs["exclude_charging"] == UNAVAILABLE_CHARGING
    assert result.result["area"] == {"basis": "user_location"}
    ctx.user_location_accuracy_m = 5200  # Định vị theo mạng
    coarse = find({"kinds": ["charging"], "near_me": True} | CAR, ctx, store)
    assert coarse.result["area"]["accuracy_km"] == 5.2
    assert any("nhập khu vực" in w for w in coarse.warnings)
    assert "21.0" not in str(result.model_dump())  # Tọa độ người dùng không vào payload LLM
    find({"kinds": ["charging"], "near_me": True, "include_unavailable": True} | CAR, ctx, store)
    assert store.locations_args[-1][2]["exclude_charging"] == ()


def test_area_term_strips_province_and_admin_words_but_keeps_numbered_district():
    assert area_term("quan 1 tp hcm", "hcm") == "quan 1"
    assert area_term("phuong cau giay thanh pho ha noi", "ha noi") == "cau giay"
    assert area_term("gan times city", None) == "times city"
    assert area_term("ha noi", "ha noi") == ""


def test_cards_show_every_found_location_in_tool_order():
    def card(ref):
        return {
            "kind": "showroom",
            "name": ref,
            "address": None,
            "distance_km": 1.0,
            "distance_basis": "area",
            "source_url": "https://example.test",
            "data_as_of": datetime(2026, 11, 1, tzinfo=UTC),
            "ref": ref,
        }

    found = {ref: card(ref) for ref in ("a", "b", "c")}
    assert [c.ref for c in location_cards(found)] == ["a", "b", "c"]
