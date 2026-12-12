from pathlib import Path

from src.generation.prompts import format_context, format_pages, load_prompt
from tests.unit.fakes import load_retrieved

APP_DIR = Path(__file__).parents[2]


def test_load_prompt_version_and_strips_header_comment():
    version, template = load_prompt(APP_DIR / "configs" / "prompts" / "answer.v2.md")
    assert version == "answer.v2"
    assert "<!--" not in template
    assert template.startswith("Bạn là trợ lý")
    assert "{context}" in template and "{question}" in template


def test_load_prompt_without_comment_keeps_text(tmp_path):
    path = tmp_path / "answer.v9.md"
    path.write_text("Câu hỏi: {question}\n", encoding="utf-8")
    assert load_prompt(path) == ("answer.v9", "Câu hỏi: {question}\n")


def test_format_context_numbers_chunks_with_location():
    context = load_retrieved()
    text = format_context(context)
    assert text.startswith(
        "[1] (fx-vf8-2024-manual-vi, trang 42, An toàn > Giám sát áp suất lốp)\n"
        + context[0].chunk.text
    )
    assert "[2] (fx-vf8-2024-manual-vi, trang 42-43, An toàn > Giám sát áp suất lốp)" in text
    assert "\n\n[3] (fx-vf8-2024-manual-vi, trang 57, Vận hành > Phanh)\n" in text


def test_format_context_markdown_chunk_has_only_section():
    r = load_retrieved()[0]
    chunk = r.chunk.model_copy(update={"page_start": None, "page_end": None})
    text = format_context([r.model_copy(update={"chunk": chunk})])
    assert text.startswith("[1] (fx-vf8-2024-manual-vi, An toàn > Giám sát áp suất lốp)\n")


def test_format_context_empty():
    assert format_context([]) == ""


def test_format_pages():
    assert format_pages(42, 42) == "trang 42"
    assert format_pages(42, 43) == "trang 42-43"
