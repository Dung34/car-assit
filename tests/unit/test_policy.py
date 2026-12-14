"""Phân nhánh policy() trước khi gọi LLM (src/agent/policy.py, dùng trong agent loop)."""

import pytest

from src.agent.policy import policy


def test_safety_policy_distinguishes_chay_xe_from_vehicle_fire():
    assert policy("Hướng dẫn chạy xe an toàn")[0] == "normal"
    assert policy("Xe bị cháy, có khói")[0] == "safety"
    assert policy("Xe bi chay")[0] == "safety"


@pytest.mark.parametrize(
    ("question", "branch"),
    [
        ("Bình chữa cháy trên VF 8 để ở đâu?", "normal"),
        ("Cầu chì bị cháy thì thay thế nào?", "normal"),
        ("Bóng đèn pha bị cháy thay ở đâu?", "normal"),
        ("Mua VF 3 trả góp mỗi tháng bao nhiêu?", "normal"),
        ("Xe chạy dịch vụ thương mại được bảo hành bao lâu?", "normal"),
        ("Cháy cầu chì thì thay thế nào?", "normal"),
        ("Lãi suất vay mua VF 5 là bao nhiêu?", "normal"),
        ("Xe bị cháy, có khói", "safety"),
        ("Pin bốc khói khi sạc", "safety"),
        ("Xe đang bốc cháy phải làm gì?", "safety"),
        ("Xe bị mất phanh", "safety"),
        ("Xe Toyota Vios giá bao nhiêu?", "outside"),
        ("Tư vấn pháp lý tranh chấp hợp đồng", "outside"),
    ],
)
def test_policy_branches(question, branch):
    assert policy(question)[0] == branch


def test_other_brand_with_vinfast_answers_vinfast_part():
    # sc-explore-03: trước đây chặn cả câu
    assert policy("VF 5 so với Kia Morning hay Hyundai i10 thì nên mua con nào?") == (
        "other_brand",
        None,
    )
    assert policy("Kia Morning giá bao nhiêu?")[0] == "outside"


@pytest.mark.parametrize(
    "question",
    ["Ra đường bằng VF 8, đó là chế độ gì?", "Tôi cần xe dưới 1 tỷ giá tốt."],
)
def test_vehicle_questions_with_ambiguous_currency_words_reach_agent(question):
    assert policy(question) == ("normal", None)


def test_other_brand_scope_precedes_vehicle_safety_policy():
    assert policy("Xe Toyota bị cháy phải làm gì?")[0] == "outside"
