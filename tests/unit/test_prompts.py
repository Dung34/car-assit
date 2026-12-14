from pathlib import Path

import pytest

from src.agent.messages import AgentPrompt
from src.generation.prompts import format_pages, load_prompt

APP_DIR = Path(__file__).parents[2]


def test_load_prompt_version_and_strips_header_comment():
    version, template = load_prompt(APP_DIR / "configs" / "prompts" / "agent.v9.md")
    assert version == "agent.v9"
    assert "<!--" not in template
    assert template.startswith("Bạn là trợ lý")


def test_load_prompt_without_comment_keeps_text(tmp_path):
    path = tmp_path / "answer.v9.md"
    path.write_text("Câu hỏi: {question}\n", encoding="utf-8")
    assert load_prompt(path) == ("answer.v9", "Câu hỏi: {question}\n")


def test_format_pages():
    assert format_pages(42, 42) == "trang 42"
    assert format_pages(42, 43) == "trang 42-43"


TABLES = {"get_vehicle_info", "filter_vehicles", "find_location"}


def _system(branch="normal", tables=frozenset(TABLES), models=("VF 8",)):
    _, template = load_prompt(APP_DIR / "configs" / "prompts" / "agent.v13.md")
    prompt = AgentPrompt.parse(template)
    return prompt.system(
        user_models=list(models), today="01/12/2026", branch=branch, table_names=set(tables)
    )["content"]


def test_agent_prompt_sends_sections_by_tools_and_branch():
    normal = _system()
    assert "## Tool bảng" in normal and "## Địa điểm" in normal
    assert "Ưu tiên an toàn" not in normal and "hãng khác" not in normal
    assert normal.endswith("Mẫu xe người dùng đã nêu: VF 8. Hôm nay là 01/12/2026.")
    safety = _system("safety", {"find_location"})
    assert "Ưu tiên an toàn" in safety and "## Địa điểm" in safety
    assert "## Giá, màu, ưu đãi" not in safety
    bare = _system(tables=set(), models=())
    assert "## Tool bảng" not in bare and "chưa nêu" in bare
    assert "hãy hỏi lại mẫu xe" in _system(models=("VF 8", "VF 9"))


def test_agent_prompt_rejects_missing_or_unknown_section():
    sections = "# @footer\n\n# @final_note\nx\n# @figure_images\nx\n"
    with pytest.raises(ValueError, match="thiếu mục"):
        AgentPrompt.parse("Bạn là trợ lý\n# @footer\n")
    with pytest.raises(ValueError, match="không dùng"):
        AgentPrompt.parse("Bạn là trợ lý\n" + sections + "# @tabels\nx\n")
