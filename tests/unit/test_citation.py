import pytest

from src.domain.citations import QUOTE_MAX_CHARS
from src.generation.citation import parse_answer
from tests.unit.fakes import load_documents, load_retrieved


def test_markers_become_citations_in_order_of_appearance():
    context, documents = load_retrieved(), load_documents()
    behavior, answer, citations = parse_answer(
        "Đèn vàng là áp suất thấp [2]. Giảm tốc độ [1][2].", context, documents
    )
    assert behavior == "answer"
    assert answer == "Đèn vàng là áp suất thấp [2]. Giảm tốc độ [1][2]."
    assert [c.marker for c in citations] == [2, 1]
    first = citations[0]
    chunk = context[1].chunk
    doc = documents[chunk.doc_id]
    assert first.chunk_id == chunk.chunk_id
    assert (first.page_start, first.page_end) == (42, 43)
    assert first.section_path == chunk.section_path
    assert first.title == doc["title"]
    assert first.source_uri == doc["source_uri"]
    assert first.quote == chunk.text[:QUOTE_MAX_CHARS]


def test_quote_truncated_from_chunk_text():
    r = load_retrieved()[0]
    long_chunk = r.chunk.model_copy(update={"text": "x" * 1000})
    _, _, citations = parse_answer("Trả lời [1]", [r.model_copy(update={"chunk": long_chunk})], {})
    assert citations[0].quote == "x" * QUOTE_MAX_CHARS


def test_out_of_range_marker_dropped_from_answer_and_citations(caplog):
    behavior, answer, citations = parse_answer("Trả lời [1] và [9][0].", load_retrieved(), {})
    assert behavior == "answer"
    assert answer == "Trả lời [1] và."
    assert [c.marker for c in citations] == [1]
    assert "[0, 9]" in caplog.text


def test_missing_document_falls_back_to_doc_id():
    context = load_retrieved()
    _, _, citations = parse_answer("Trả lời [3]", context, {})
    assert citations[0].title == context[2].chunk.doc_id
    assert citations[0].source_uri == ""


def test_clarify_prefix():
    behavior, answer, citations = parse_answer(
        "CLARIFY: Bạn dùng xe đời nào?", load_retrieved(), {}
    )
    assert (behavior, answer, citations) == ("clarify", "Bạn dùng xe đời nào?", [])


def test_abstain_prefix_keeps_citations():
    behavior, answer, citations = parse_answer(
        "  ABSTAIN: Tài liệu chỉ nói về áp suất lốp [1].", load_retrieved(), {}
    )
    assert behavior == "abstain"
    assert answer == "Tài liệu chỉ nói về áp suất lốp [1]."
    assert [c.marker for c in citations] == [1]


def test_answer_without_valid_citation_is_kept():
    for text in ("Áp suất là 250 kPa.", "Áp suất là 250 kPa [7]."):
        assert parse_answer(text, load_retrieved(), {}) == ("answer", "Áp suất là 250 kPa.", [])


def test_empty_context_has_no_valid_marker():
    assert parse_answer("Trả lời [1]", [], {}) == ("answer", "Trả lời", [])


def test_grouped_and_range_markers_split_into_single_markers():
    behavior, answer, citations = parse_answer(
        "Áp suất 200 kPa [1, 2]. Giảm tốc [2-3]; phanh [3,1].", load_retrieved(), {}
    )
    assert behavior == "answer"
    assert answer == "Áp suất 200 kPa [1][2]. Giảm tốc [2][3]; phanh [3][1]."
    assert [c.marker for c in citations] == [1, 2, 3]


def test_group_keeps_only_in_range_markers(caplog):
    _, answer, citations = parse_answer("Trả lời [1, 9].", load_retrieved(), {})
    assert answer == "Trả lời [1]."
    assert [c.marker for c in citations] == [1]
    assert "[9]" in caplog.text


@pytest.mark.parametrize(
    "text", ["Áp dụng cho đời xe [2021] [1].", "Áp dụng cho đời xe [2021-2023] [1]."]
)
def test_long_bracketed_number_is_content_not_marker(text):
    _, answer, citations = parse_answer(text, load_retrieved(), {})
    assert answer == text
    assert [c.marker for c in citations] == [1]


@pytest.mark.parametrize(
    "text",
    [
        "**CLARIFY:** Bạn dùng xe đời nào?",
        "Clarify: Bạn dùng xe đời nào?",
        "**CLARIFY**: Bạn dùng xe đời nào?",
    ],
)
def test_clarify_prefix_tolerates_case_and_markdown(text):
    assert parse_answer(text, load_retrieved(), {}) == ("clarify", "Bạn dùng xe đời nào?", [])


def test_known_behavior_skips_prefix_parsing():
    # Agent trả JSON: behavior đã biết, text không có tiền tố; clarify không có [n] vẫn giữ nội dung
    assert parse_answer("Bạn dùng xe nào?", [], {}, behavior="clarify") == (
        "clarify",
        "Bạn dùng xe nào?",
        [],
    )
    behavior, answer, citations = parse_answer(
        "Chỉ thấy [1].", load_retrieved(), {}, behavior="abstain"
    )
    assert (behavior, answer, [c.marker for c in citations]) == ("abstain", "Chỉ thấy [1].", [1])
    assert parse_answer("Không nguồn.", [], {}, behavior="answer") == ("answer", "Không nguồn.", [])


def test_versioned_document_citation_carries_version_label():
    context = load_retrieved()
    doc_id = context[0].chunk.doc_id
    versioned = {"doc_family": "f", "version": "my2022", "effective_date": "2022-03-01"}
    _, _, citations = parse_answer("Trả lời [1]", context, {doc_id: versioned})
    assert citations[0].version == "bản my2022, hiệu lực 01/03/2022"
    _, _, citations = parse_answer("Trả lời [1]", context, load_documents())
    assert citations[0].version is None  # Tài liệu chưa đăng ký family
