from pathlib import Path

import pytest

from scripts.ask import main as ask_main
from src.core.config import get_settings
from src.core.errors import LLMError
from src.generation.answer import answer_question
from src.generation.citation import NO_EVIDENCE
from src.generation.prompts import load_prompt
from tests.unit.fakes import CONTRACT, FakeLLM, load_retrieved, write_snapshot

APP_DIR = Path(__file__).parents[2]


def _ask(llm, context, max_context_chunks: int = 5):
    version, template = load_prompt(APP_DIR / "configs" / "prompts" / "answer.v2.md")
    return answer_question(
        "Đèn cảnh báo áp suất lốp màu vàng nghĩa là gì?",
        context,
        llm=llm,
        template=template,
        prompt_version=version,
        documents={},
        max_context_chunks=max_context_chunks,
    )


def test_answer_with_citation_usage_and_metadata():
    llm = FakeLLM()
    context = load_retrieved()
    answer = _ask(llm, context)
    assert answer.behavior == "answer"
    assert answer.answer == "Đèn vàng nghĩa là áp suất lốp thấp [1]."
    assert [c.chunk_id for c in answer.citations] == [context[0].chunk.chunk_id]
    assert answer.context == context
    assert answer.llm_model == "fake/llm-served"
    assert answer.prompt_version == "answer.v2"
    assert (answer.usage.input_tokens, answer.usage.output_tokens) == (7, 2)
    assert answer.latency_ms >= 0


def test_prompt_contains_question_and_numbered_context():
    llm = FakeLLM()
    _ask(llm, load_retrieved())
    prompt = llm.prompts[0]
    assert "Câu hỏi: Đèn cảnh báo áp suất lốp màu vàng nghĩa là gì?" in prompt
    assert "[1] (fx-vf8-2024-manual-vi, trang 42, An toàn > Giám sát áp suất lốp)" in prompt
    assert "{context}" not in prompt


def test_context_truncated_to_max_chunks():
    llm = FakeLLM("Trả lời [1][2].")
    answer = _ask(llm, load_retrieved(), max_context_chunks=2)
    assert len(answer.context) == 2
    assert "[2] (" in llm.prompts[0]
    assert "[3] (" not in llm.prompts[0]  # Prompt có ví dụ "[1][3]", chỉ xét dòng context


def test_marker_beyond_truncated_context_is_dropped():
    answer = _ask(FakeLLM("Phanh tự động [3]."), load_retrieved(), max_context_chunks=2)
    assert (answer.behavior, answer.answer, answer.citations) == ("abstain", NO_EVIDENCE, [])


def test_empty_context_abstains_without_calling_llm():
    llm = FakeLLM()
    answer = _ask(llm, [])
    assert llm.prompts == []
    assert (answer.behavior, answer.answer) == ("abstain", NO_EVIDENCE)
    assert answer.llm_model == "fake/llm"


def test_llm_error_propagates():
    with pytest.raises(LLMError):
        _ask(FakeLLM(error=LLMError("boom")), load_retrieved())


@pytest.fixture
def snapshot_dir(tmp_path):
    return write_snapshot(tmp_path / "processed", (CONTRACT / "chunks.jsonl").read_bytes())


def test_ask_answer_prints_answer_and_citations(snapshot_dir, monkeypatch, capsys):
    monkeypatch.setattr("scripts.ask.make_llm", lambda settings: FakeLLM())
    question = "Đèn cảnh báo áp suất lốp màu vàng"
    args = [question, "--method", "bm25", "--snapshot-dir", str(snapshot_dir), "--answer"]
    assert ask_main(args) == 0
    out = capsys.readouterr().out
    assert "--- answer · fake/llm-served · answer.v2" in out
    assert "Đèn vàng nghĩa là áp suất lốp thấp [1]." in out
    assert "[1] fx-vf8-2024-manual-vi · trang 42: " in out


def test_ask_answer_requires_llm_config_before_retrieval(snapshot_dir, monkeypatch, capsys):
    monkeypatch.setenv("LLM_MODEL", "")
    monkeypatch.setattr(
        "scripts.ask.load_retrievers", lambda *a, **k: pytest.fail("không được chạy retrieval")
    )
    get_settings.cache_clear()
    try:
        args = ["câu hỏi", "--method", "bm25", "--snapshot-dir", str(snapshot_dir), "--answer"]
        assert ask_main(args) == 1
    finally:
        get_settings.cache_clear()
    assert "LLM_MODEL" in capsys.readouterr().err
