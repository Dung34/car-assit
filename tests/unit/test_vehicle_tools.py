"""get_vehicle_info (gộp giá/màu/ưu đãi/mô tả), lăn bánh, trả góp theo mẫu + đời xe.

Kiểm: mẫu nhiều đời mà không nêu đời thì hỏi lại; không lẫn dữ liệu giữa đời/mẫu; phép tính do code.
"""

from datetime import date
from decimal import Decimal

import pytest

from src.tools.costs import installment_schedule
from tests.unit.tool_fixtures import context, dataset, registry, row

OLD, NEW = "vf-9", "vf-9-all-new"
PROMO = {
    "benefit_type": "gift",
    "percent": None,
    "amount_vnd": None,
    "up_to": False,
    "eligibility": "",
    "valid_from": date(2026, 1, 1),
    "valid_to": None,
}


def color(name, model, line, group, surcharge, hexcode):
    return row(
        name,
        model=model,
        line_key=line,
        color_group=group,
        color_name=None,
        hex=hexcode,
        surcharge_vnd=surcharge,
    )


def line_context():
    ctx = context()
    base = dataset()
    facts = ctx.queries.facts
    facts["vehicle_versions"] = [
        row(
            "v1",
            model="VF 9",
            version_key="vf9-eco",
            version_name="VF 9 Eco",
            aliases=[],
            line_key=OLD,
            line_name="VF 9",
        ),
        row(
            "v2",
            model="VF 9",
            version_key="vf9-all-new",
            version_name="VF 9 All New",
            aliases=[],
            line_key=NEW,
            line_name="VF 9 All New",
        ),
    ]
    facts["prices"] = [
        *base.facts["prices"],
        row(
            "p2",
            version_key="vf9-all-new",
            list_price_vnd=200_000_000,
            vat_included=True,
            valid_from=date(2026, 1, 1),
            valid_to=None,
            date_basis="unspecified",
            condition="",
            choice_group=None,
        ),
    ]
    facts["colors"] = [
        color("c1", "VF 9", OLD, "basic", None, "#ffffff"),
        color("c2", "VF 9", NEW, "basic", None, "#000000"),
        color("c3", "VF 9", NEW, "advanced", 12_000_000, None) | {"swatch_uri": "https://x/a.webp"},
        color("c4", "VF 3", None, "basic", None, "#ff0000"),
    ]
    facts["promotions"] = [
        row("pr1", model="VF 9", line_key=OLD, title="Ưu đãi đời cũ", **PROMO),
        row("pr2", model="VF 9", line_key=NEW, title="Ưu đãi All New", **PROMO),
        row("pr3", model="VF 9", line_key=None, title="Ưu đãi chung", **PROMO),
        row(
            "pr4",
            model="VF 9",
            line_key=OLD,
            title="Đã hết hạn",
            **PROMO | {"valid_to": date(2026, 2, 1)},
        ),
        row("pr5", model="VF 3", line_key=None, title="Ưu đãi VF 3", **PROMO),
    ]
    facts["vehicle_sections"] = [
        row("s1", model="VF 9", line_key=OLD, section="interior", seq=1, text="Nội thất cũ 2"),
        row("s2", model="VF 9", line_key=OLD, section="interior", seq=0, text="Nội thất cũ 1"),
        row("s3", model="VF 9", line_key=NEW, section="overview", seq=0, text="Tổng quan mới"),
    ]
    return ctx


def call(name, args, ctx):
    return registry().call(name, args, ctx)


def info(ctx, *vehicles, include=("prices",), **extra):
    return call(
        "get_vehicle_info", {"vehicles": list(vehicles), "include": list(include)} | extra, ctx
    )


def test_model_with_several_lines_asks_back_and_never_picks_old_line():
    result = info(line_context(), {"model": "VF 9"})
    assert result.status == "need_info"
    assert result.missing_fields == ["vehicle.line"]
    assert result.result["choices"]["vehicle.line"] == ["VF 9", "VF 9 All New"]


def test_missing_lines_of_several_vehicles_are_asked_in_one_need_info():
    result = info(line_context(), {"model": "VF 9"}, {"model": "VF 9 All New"}, {"model": "VF 10"})
    assert result.missing_fields == ["vehicles[0].line", "vehicles[2].model"]


def test_line_name_not_in_catalog_still_resolves_model_and_line():
    vehicle = info(line_context(), {"model": "VF 9 All New"}).result["vehicles"][0]
    assert (vehicle["model"], vehicle["line_key"]) == ("VF 9", NEW)
    assert [v["version_key"] for v in vehicle["versions"]] == ["vf9-all-new"]


def test_promotions_by_line_include_shared_rows_and_skip_expired_and_other_models():
    ctx = line_context()
    titles = {
        p["title"]
        for p in info(ctx, {"model": "VF 9", "line": "VF 9"}, include=["promotions"]).result[
            "vehicles"
        ][0]["promotions"]
    }
    assert titles == {"Ưu đãi đời cũ", "Ưu đãi chung"}
    result = info(ctx, {"model": "VF 9", "line": "All New"}, include=["promotions"])
    assert any("hạn kết thúc" in w for w in result.warnings)
    assert any("Không tự trừ ưu đãi" in w for w in result.warnings)


def test_colors_follow_line_and_version_picks_its_line():
    ctx = line_context()
    new = info(ctx, {"model": "VF 9", "line": "All New"}, include=["colors"]).result
    assert [c["surcharge_vnd"] for c in new["vehicles"][0]["colors"]] == [None, 12_000_000]
    old = info(ctx, {"model": "VF 9", "version": "vf9eco"}, include=["colors"]).result
    assert old["vehicles"][0]["line_key"] == OLD
    assert [c["hex"] for c in old["vehicles"][0]["colors"]] == ["#ffffff"]


def test_features_return_whole_section_in_order_and_fall_back_to_overview():
    ctx = line_context()
    old = info(ctx, {"model": "VF 9", "line": "VF 9"}, include=["features"])
    assert old.result["vehicles"][0]["features"]["interior"]["paragraphs"] == [
        "Nội thất cũ 1",
        "Nội thất cũ 2",
    ]
    new = info(ctx, {"model": "VF 9", "line": "All New"}, include=["features"])
    assert new.result["vehicles"][0]["features"]["overview"]["paragraphs"] == ["Tổng quan mới"]
    assert any("chỉ có mục tổng quan" in w for w in new.warnings)
    missing = info(
        ctx, {"model": "VF 9", "line": "VF 9"}, include=["features"], sections=["safety"]
    )
    assert missing.status == "no_data"


def test_comparison_is_computed_by_code():
    ctx = line_context()
    result = info(
        ctx,
        {"model": "VF 9", "line": "VF 9"},
        {"model": "VF 9", "line": "All New"},
        include=["prices", "colors"],
    )
    prices = result.result["comparison"]["prices"]
    assert [p["min_diff_vs_first_vnd"] for p in prices] == [0, 100_000_000]
    colors = result.result["comparison"]["colors"]
    assert [c["advanced_surcharge_vnd"] for c in colors] == [None, 12_000_000]


def purchase(ctx, name, **args):
    return call(name, {"model": "VF 9", "line": "All New"} | args, ctx)


def test_on_road_asks_color_group_when_line_has_advanced_colors_then_adds_surcharge():
    ctx = line_context()
    result = purchase(ctx, "estimate_on_road_cost", province="Hà Nội")
    assert result.missing_fields == ["vehicle.color_group"]
    choices = result.result["choices"]["vehicle.color_group"]
    assert choices[1] == {"color_group": "advanced", "surcharge_vnd": 12_000_000}
    result = purchase(ctx, "estimate_on_road_cost", color_group="advanced")
    assert result.missing_fields == ["province"]
    result = purchase(ctx, "estimate_on_road_cost", color_group="advanced", province="HN")
    assert result.result["vehicle"]["vehicle_price_vnd"] == 212_000_000
    assert result.result["province"] == "hanoi"
    assert result.result["complete"] is False
    assert any("Chưa trừ ưu đãi" in w for w in result.warnings)


def test_installment_needs_user_rate_and_schedule_sums_to_loan():
    ctx = line_context()
    args = {"color_group": "basic", "down_payment_percent": 20, "term_months": 12}
    assert purchase(ctx, "estimate_installment", **args).missing_fields == [
        "annual_interest_rate_percent"
    ]
    result = purchase(ctx, "estimate_installment", **args, annual_interest_rate_percent=9)
    assert result.result["loan_vnd"] == 160_000_000
    schedule = result.result["schedule"]
    assert sum(r["principal_vnd"] for r in schedule) == 160_000_000
    assert schedule[-1]["balance_vnd"] == 0
    assert "mặc định" in result.result["assumptions"][0]


@pytest.mark.parametrize("method", ["declining_balance", "annuity"])
def test_installment_schedule_formulas(method):
    plan = installment_schedule(120_000_000, 12, Decimal("12"), method)
    rows = plan["schedule"]
    assert sum(r["principal_vnd"] for r in rows) == 120_000_000
    assert rows[0]["interest_vnd"] == 1_200_000  # 1%/tháng trên dư nợ đầu
    if method == "annuity":
        assert len({r["payment_vnd"] for r in rows[:-1]}) == 1
    else:
        assert len({r["principal_vnd"] for r in rows[:-1]}) == 1
    assert plan["summary"]["total_paid_vnd"] == 120_000_000 + plan["summary"]["total_interest_vnd"]


def test_zero_rate_annuity_is_principal_only():
    plan = installment_schedule(12_000_000, 12, Decimal("0"), "annuity")
    assert plan["summary"]["total_interest_vnd"] == 0
    assert {r["payment_vnd"] for r in plan["schedule"]} == {1_000_000}


def test_features_are_capped_and_overview_is_not_offered_to_llm():
    from src.tools.vehicle_info import FEATURES_MAX_CHARS, clip_paragraphs

    kept, omitted = clip_paragraphs(["a" * 500, "b" * 500, "c" * 500], 1200)
    assert (len(kept), omitted) == (2, 1)
    kept, omitted = clip_paragraphs(["x" * 5000], 1000)
    assert len(kept[0]) == 1000 and kept[0].endswith("…")
    ctx = line_context()
    long_rows = [
        row(f"long{i}", model="VF 9", line_key=OLD, section=section, seq=i, text="y" * 900)
        for section in ("exterior", "interior", "safety", "performance")
        for i in range(4)
    ]
    ctx.queries.facts["vehicle_sections"] = long_rows
    result = info(ctx, {"model": "VF 9", "line": "VF 9"}, include=["features"])
    features = result.result["vehicles"][0]["features"]
    total = sum(len(t) for f in features.values() for t in f["paragraphs"])
    assert total <= FEATURES_MAX_CHARS
    assert all(f.get("omitted_paragraphs") for f in features.values())
    assert any("rút gọn" in w for w in result.warnings)
    bad = info(ctx, {"model": "VF 9", "line": "VF 9"}, include=["features"], sections=["overview"])
    assert bad.code == "invalid_input"


def test_match_version_accepts_short_names_but_not_ambiguous_ones():
    from src.tools.vehicles import match_version

    def v(key, name, model="VF 7"):
        return {"version_key": key, "version_name": name, "model": model, "aliases": []}

    vf9 = [
        v("vf9-eco", "Vinfast VF 9 Eco (Pin CATL)", "VF 9"),
        v("vf9-plus", "Vinfast VF 9 Plus (Pin CATL)", "VF 9"),
    ]
    assert match_version("Plus", vf9)["version_key"] == "vf9-plus"
    assert match_version("VF 9 Plus", vf9)["version_key"] == "vf9-plus"
    assert match_version("bản Eco", vf9)["version_key"] == "vf9-eco"
    assert match_version("Vinfast VF 9 Eco (Pin CATL)", vf9)["version_key"] == "vf9-eco"
    vf7 = [
        v("eco", "VinFast VF 7 Eco"),
        v("p1", "VinFast VF 7 Plus 1 cầu"),
        v("p2", "VinFast VF 7 Plus 2 cầu"),
    ]
    assert match_version("Plus", vf7) is None  # Hai bản Plus: hỏi lại
    assert match_version("Plus 2 cầu", vf7)["version_key"] == "p2"
    assert match_version("Max", vf7) is None
