import unicodedata
from unittest.mock import Mock, patch

import pymupdf
import pytest
from pypdf import PdfWriter

from src.domain.documents import Chunk, PageText, ParsedDocument, TextBlock
from src.domain.evaluation import Evidence
from src.domain.ports import Chunker, Parser
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.chunkers.structured import StructuredChunker
from src.ingestion.errors import IngestionError, UnsupportedFormatError
from src.ingestion.parsers.markdown import MarkdownParser
from src.ingestion.parsers.pdf import PDFParser
from src.ingestion.parsers.pdf_structured import (
    StructuredPDFParser,
    _heading_depth,
    _is_page_number,
    _normalized,
    _pattern,
    _records,
    _State,
    _table_blocks,
)
from src.ingestion.pdf_layout import PageLayout, Table
from src.ingestion.validate import validate_parsed, validate_source


def test_pdf_physical_pages_labels_and_blank_page(pdf_file, make_document):
    parser = PDFParser()
    assert isinstance(parser, Parser)
    parsed = parser.parse(pdf_file, make_document(pdf_file))
    assert [page.page for page in parsed.pages] == [1, 2, 3]
    assert [page.page_label for page in parsed.pages] == ["i", "ii", "iii"]
    assert "page one" in parsed.pages[0].text
    assert not parsed.pages[1].text.strip()
    assert len(validate_parsed(parsed)) == 1
    chunks = FixedSizeChunker().chunk(parsed)
    assert [chunk.page_start for chunk in chunks] == [1, 3]
    assert chunks[1].evidence_units() == {"fx-manual-vi@p3"}


def test_scanned_pdf_reports_ocr(tmp_path, make_document):
    path = tmp_path / "scan.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.write(path)
    with pytest.raises(IngestionError, match="OCR"):
        validate_parsed(PDFParser().parse(path, make_document(path)))


def test_invalid_pdf(tmp_path, make_document):
    path = tmp_path / "bad.pdf"
    path.write_bytes(b"not a PDF")
    with pytest.raises(IngestionError, match="Cannot parse PDF"):
        PDFParser().parse(path, make_document(path))


def test_encrypted_pdf(tmp_path, make_document):
    path = tmp_path / "secret.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("password")
    writer.write(path)
    with pytest.raises(IngestionError, match="Password-protected"):
        PDFParser().parse(path, make_document(path))


def test_markdown_h1_and_nested_headings(markdown_file, make_document):
    parser = MarkdownParser()
    assert isinstance(parser, Parser)
    parsed = parser.parse(markdown_file, make_document(markdown_file))
    assert [page.section_path for page in parsed.pages] == [
        ["An toàn"],
        ["An toàn", "Kiểm tra"],
        ["Bảo dưỡng"],
    ]
    assert all(page.page is None for page in parsed.pages)
    assert "## Kiểm tra" in parsed.pages[1].text
    chunks = FixedSizeChunker().chunk(parsed)
    assert chunks[1].section_path == ["An toàn", "Kiểm tra"]
    assert chunks[0].evidence_units() == chunks[1].evidence_units()
    assert validate_parsed(parsed) == []


def test_markdown_blocks_keep_tables_with_caption_and_header(tmp_path, make_document):
    path = tmp_path / "policy.md"
    path.write_text(
        "# Bảo hành\n\n## Thời hạn\n\nĐoạn mở đầu dài\nhai dòng.\n\n"
        "**Xe dịch vụ**\n\n| Dòng xe | Thời hạn |\n| --- | --- |\n"
        "| VF 3 | 3 năm |\n| VF 7 | 3 năm |\n\n"
        "- Mục một\n  tiếp dòng\n- Mục hai\n",
        encoding="utf-8",
    )
    parsed = MarkdownParser().parse(path, make_document(path))
    page = parsed.pages[1]
    assert page.section_path == ["Bảo hành", "Thời hạn"]
    assert page.blocks == [
        TextBlock(header="Bảo hành\nThời hạn", rows=["Đoạn mở đầu dài hai dòng."]),
        TextBlock(
            header="Bảo hành\nThời hạn\n**Xe dịch vụ**\n| Dòng xe | Thời hạn |\n| --- | --- |",
            rows=["| VF 3 | 3 năm |", "| VF 7 | 3 năm |"],
        ),
        TextBlock(header="Bảo hành\nThời hạn", rows=["- Mục một tiếp dòng", "- Mục hai"]),
    ]
    # Fixed chunker vẫn cắt theo text gốc, snapshot cũ không đổi
    assert "| VF 3 | 3 năm |" in page.text


def test_markdown_long_table_split_repeats_table_header(tmp_path, make_document):
    rows = "".join(f"| Dòng xe số {i:02d} có tên khá dài | {i} năm |\n" for i in range(30))
    path = tmp_path / "table.md"
    path.write_text(f"# Bảng\n\n| Dòng xe | Thời hạn |\n| --- | --- |\n{rows}", encoding="utf-8")
    chunks = StructuredChunker(chunk_size=300, chunk_overlap=50).chunk(
        MarkdownParser().parse(path, make_document(path))
    )
    assert len(chunks) > 1
    assert all(c.text.startswith("Bảng\n| Dòng xe | Thời hạn |\n| --- | --- |\n|") for c in chunks)
    assert all(len(c.text) <= 300 for c in chunks)
    body = [line for c in chunks for line in c.text.splitlines()[3:]]
    assert body == rows.splitlines()  # Không mất, không lặp, không cắt giữa dòng


def test_markdown_header_only_table_kept_as_text(tmp_path, make_document):
    path = tmp_path / "empty.md"
    path.write_text("# A\n\nBảng áp suất:\n\n| Lốp | Áp suất |\n| --- | --- |\n", encoding="utf-8")
    blocks = MarkdownParser().parse(path, make_document(path)).pages[0].blocks
    assert blocks == [
        TextBlock(header="A", rows=["Bảng áp suất:", "| Lốp | Áp suất |", "| --- | --- |"])
    ]
    chunks = StructuredChunker().chunk(MarkdownParser().parse(path, make_document(path)))
    assert "Bảng áp suất:" in chunks[0].text


def test_markdown_caption_only_from_paragraph(tmp_path, make_document):
    path = tmp_path / "list.md"
    path.write_text("# A\n\n- mục\n\n| x | y |\n| - | - |\n| 1 | 2 |\n", encoding="utf-8")
    blocks = MarkdownParser().parse(path, make_document(path)).pages[0].blocks
    assert blocks[0] == TextBlock(header="A", rows=["- mục"])
    assert blocks[1].header == "A\n| x | y |\n| - | - |"


def test_markdown_fences_setext_and_unicode(tmp_path, make_document):
    path = tmp_path / "unicode.md"
    source = "Mở đầu\n\nTiêu đề\n====\nÁp suất\n```md\n# code\n```\n# Sau\nKết thúc"
    path.write_text(unicodedata.normalize("NFD", source), encoding="utf-8")
    parsed = MarkdownParser().parse(path, make_document(path))
    assert [p.section_path[0] for p in parsed.pages] == [
        "Phần mở đầu",
        "Tiêu đề",
        "Sau",
    ]
    assert "# code" in parsed.pages[1].text
    assert all(unicodedata.is_normalized("NFC", p.text) for p in parsed.pages)


def test_markdown_without_heading_uses_intro(tmp_path, make_document):
    path = tmp_path / "plain.md"
    path.write_text("Nội dung không có heading", encoding="utf-8")
    parsed = MarkdownParser().parse(path, make_document(path))
    assert parsed.pages[0].section_path == ["Phần mở đầu"]
    assert parsed.pages[0].section_id == "~intro"


@pytest.mark.parametrize(
    "content",
    [
        "#\ntext\n#\nother",
        "# Một\na\n# Một\nb",
        "# A B\na\n# A-B\nb",
        "# Pin\na\n# PIN\nb",
        "# !!!\na\n# ???\nb",
    ],
)
def test_ambiguous_markdown_headings_get_distinct_ids(tmp_path, make_document, content):
    path = tmp_path / "ambiguous.md"
    path.write_text(content, encoding="utf-8")
    parsed = MarkdownParser().parse(path, make_document(path))
    validate_parsed(parsed)
    assert len({p.section_id for p in parsed.pages}) == 2
    for chunker in (FixedSizeChunker(20, 2), FixedSizeChunker(50, 5)):
        chunks = chunker.chunk(parsed)
        for page in parsed.pages:
            expected = Evidence(doc_id=parsed.document.doc_id, section_id=page.section_id).unit()
            assert any(expected in c.evidence_units() for c in chunks)


def test_intro_does_not_collide_with_h1_title(tmp_path, make_document):
    path = tmp_path / "intro.md"
    path.write_text("badge\n\n# VF 8 Manual\ntext", encoding="utf-8")
    parsed = MarkdownParser().parse(path, make_document(path, title="VF 8 Manual"))
    validate_parsed(parsed)
    assert [p.section_id for p in parsed.pages] == ["~intro", "vf-8-manual"]


def test_heading_tree_resets_siblings_and_keeps_blockquote_code(tmp_path, make_document):
    path = tmp_path / "tree.md"
    path.write_text(
        "# Root\n## A\n### X\ntext\n## B\ntext\n"
        "> # Quoted heading\n\n```\n# Code\n```\n# Next\ntext",
        encoding="utf-8",
    )
    parsed = MarkdownParser().parse(path, make_document(path))
    assert [p.section_path for p in parsed.pages] == [
        ["Root"],
        ["Root", "A"],
        ["Root", "A", "X"],
        ["Root", "B"],
        ["Next"],
    ]
    assert "# Code" in parsed.pages[3].text


def test_setext_multiline_and_non_paragraph_blocks(tmp_path, make_document):
    path = tmp_path / "setext.md"
    path.write_text("Hướng dẫn sạc\nnhanh DC\n===\ntext", encoding="utf-8")
    parsed = MarkdownParser().parse(path, make_document(path))
    assert len(parsed.pages) == 1
    assert parsed.pages[0].section_path == ["Hướng dẫn sạc nhanh DC"]
    for text in ("## foo\n===\ntext", "- foo\n===\ntext"):
        path.write_text(text, encoding="utf-8")
        parsed = MarkdownParser().parse(path, make_document(path))
        assert all(p.section_id == "~intro" for p in parsed.pages)


def test_nul_cleaned_in_pdf_and_markdown(pdf_file, tmp_path, make_document):
    reader = Mock(is_encrypted=False, page_labels=["1"])
    reader.pages = [Mock(extract_text=Mock(return_value="Text\x00 value"))]
    with patch("src.ingestion.parsers.pdf.PdfReader", return_value=reader):
        parsed = PDFParser().parse(pdf_file, make_document(pdf_file))
    assert parsed.pages[0].text == "Text value"
    assert "PDF page 1" in validate_parsed(parsed)[0]
    path = tmp_path / "nul.md"
    path.write_bytes("# Pi\x00n\nSạ\x00c điện".encode())
    parsed = MarkdownParser().parse(path, make_document(path))
    assert parsed.pages[0].section_path == ["Pin"]
    assert len(validate_parsed(parsed)) == 2
    assert all("\x00" not in c.text for c in FixedSizeChunker().chunk(parsed))


def test_validation_rejects_uncleaned_nul(markdown_file, make_document):
    parsed = ParsedDocument(
        document=make_document(markdown_file),
        pages=[
            PageText(section_path=["Root"], text="text\x00bad"),
        ],
    )
    with pytest.raises(IngestionError, match="NUL"):
        validate_parsed(parsed)


def test_old_chunk_and_evidence_without_section_id_still_match():
    chunk = Chunk(
        chunk_id="legacy-manual#12345678#00000",
        doc_id="legacy-manual",
        seq=0,
        text="old text",
        section_path=["An toàn"],
        chunker="fixed",
        chunk_config_hash="12345678",
        doc_type="manual",
    )
    assert chunk.evidence_units() == {Evidence(doc_id="legacy-manual", section="An toàn").unit()}


@pytest.mark.parametrize("size,overlap", [(0, 0), (10, 10), (10, -1), (10, 11), (True, 0)])
def test_bad_chunk_config(size, overlap):
    with pytest.raises(ValueError):
        FixedSizeChunker(size, overlap)


def test_chunk_overlap_coverage_metadata_and_ids(markdown_file, make_document):
    document = make_document(markdown_file)
    parsed = ParsedDocument(
        document=document,
        pages=[
            PageText(section_path=["Test"], text="0123456789abcdefghij"),
        ],
    )
    chunker = FixedSizeChunker(chunk_size=10, chunk_overlap=3)
    assert isinstance(chunker, Chunker)
    chunks = chunker.chunk(parsed)
    assert [c.text for c in chunks] == ["0123456789", "789abcdefg", "efghij"]
    assert chunks == chunker.chunk(parsed)
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert [c.seq for c in chunks] == [0, 1, 2]
    assert all(c.model == document.model and c.doc_type == document.doc_type for c in chunks)
    assert all(c.evidence_units() == {"fx-manual-vi@stest"} for c in chunks)
    assert chunker.config_hash() != FixedSizeChunker(11, 3).config_hash()


def test_source_validation_checksum_timezone_and_format(markdown_file, make_document):
    document = make_document(markdown_file)
    validate_source(markdown_file, document)
    with pytest.raises(IngestionError, match="Checksum"):
        validate_source(markdown_file, document.model_copy(update={"checksum_sha256": "0" * 64}))
    with pytest.raises(IngestionError, match="timezone"):
        validate_source(
            markdown_file,
            document.model_copy(
                update={
                    "retrieved_at": document.retrieved_at.replace(tzinfo=None),
                }
            ),
        )
    with pytest.raises(UnsupportedFormatError):
        validate_source(markdown_file, document.model_copy(update={"format": "html"}))


def test_empty_and_invalid_utf8_markdown(tmp_path, make_document):
    path = tmp_path / "empty.md"
    path.write_bytes(b"\n \t")
    with pytest.raises(IngestionError, match="no usable text"):
        MarkdownParser().parse(path, make_document(path))
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(IngestionError, match="UTF-8"):
        MarkdownParser().parse(path, make_document(path))


def test_structured_pdf_keeps_text_near_edges_unless_it_repeats(tmp_path, make_document):
    path = tmp_path / "edges.pdf"
    pdf = pymupdf.open()
    for number, top_line in enumerate(
        ("bao hanh 2 nam", "dong dau khac", "them dong dau", "tu"), 1
    ):
        page = pdf.new_page(width=280, height=400)
        page.insert_text((20, 20), top_line)
        page.insert_text((20, 60), f"than trang {number} day du.")
        page.insert_text((20, 385), "dong cuoi quan trong")
        page.insert_text((200, 395), str(number + 10))
    pdf.save(path)
    pdf.close()
    pages = StructuredPDFParser(30, 34).parse(path, make_document(path)).pages
    assert "bao hanh 2 nam" in pages[0].text  # Dòng đầu không lặp là nội dung, không mất số
    assert "dong cuoi quan trong" not in pages[0].text  # Lặp trên mọi trang là footer
    assert not any(line.isdigit() for page in pages for line in page.text.split("\n"))


def _grid_pdf(path, rows, heading):
    """Ba trang giống nhau để header lặp: header, số trang, đoạn chữ và bảng có nét kẻ."""
    pdf = pymupdf.open()
    for number in (12, 13, 14):
        page = pdf.new_page(width=400, height=400)
        page.insert_text((20, 20), "HEADER CHUONG")
        page.insert_text((200, 385), str(number))
        page.insert_text((20, 50), heading)
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                rect = pymupdf.Rect(20 + c * 60, 70 + r * 20, 80 + c * 60, 90 + r * 20)
                page.draw_rect(rect)
                page.insert_text((rect.x0 + 3, rect.y1 - 6), text)
    pdf.save(path)
    pdf.close()


def test_structured_pdf_keeps_chapter_drops_page_number_and_flattens_table(tmp_path, make_document):
    path = tmp_path / "table.pdf"
    rows = [["SOC", "LED1", "LED2", "LED3"], ["10%", "On", "On", "Off"]]
    _grid_pdf(path, rows, "Body text.")
    page = StructuredPDFParser(30, 34).parse(path, make_document(path)).pages[0]
    text, table = page.blocks
    assert (text.header, text.rows) == ("HEADER CHUONG", ["Body text."])
    assert table.header == "HEADER CHUONG\nSOC | LED1 | LED2 | LED3"
    assert table.rows == ["SOC: 10%; On: LED1, LED2; LED3: Off"]
    assert page.text == "Body text.\nSOC: 10%; On: LED1, LED2; LED3: Off"  # validate_parsed đọc


def test_structured_normalizes_words_once_at_the_boundary():
    words = [(0, 0, 1, 1, "Ă\u0301c\x00", 0, 0, 0)]
    layout = PageLayout(pymupdf.Rect(0, 0, 9, 9), words, [], [], [], [])
    normalized, warnings = _normalized(layout, 7)
    assert normalized.words[0][4] == "Ắc" and "page 7" in warnings[0]
    empty = PageLayout(pymupdf.Rect(0, 0, 9, 9), [], [], [], [], [])
    assert _normalized(empty, 1) == (empty, [])


def _table(rows, x0=20.0):
    """Lưới dựng tay: find_tables không ổn định trên PDF giả lập ít hàng."""
    words, grid = [], []
    for r, row in enumerate(rows):
        cells = []
        for c, text in enumerate(row):
            rect = pymupdf.Rect(x0 + c * 60, r * 20, x0 + 60 + c * 60, 20 + r * 20)
            cells.append(rect)
            if text:
                words.append((rect.x0, rect.y0, rect.x1, rect.y1, text, r, c, 0))
        grid.append(cells)
    return Table(pymupdf.Rect(x0, 0, x0 + 240, 20 * len(rows)), grid, []), words


def test_structured_table_continuation_inherits_header():
    table, words = _table([["SOC", "LED1", "LED2", "LED3"], ["10%", "On", "On", "Off"]])
    _, header = _table_blocks(table, words, None, _State())
    table, words = _table([["90%", "On", "Off", "Off"]])
    (rendered,), inherited = _table_blocks(table, words, header, _State())
    assert rendered.header == "SOC | LED1 | LED2 | LED3"
    assert rendered.rows == ["SOC: 90%; LED1: On; Off: LED2, LED3"]
    assert inherited is header
    # Lề trái khác nên không phải cùng bảng
    table, words = _table([["90%", "On", "Off", "Off"]], x0=100.0)
    assert _table_blocks(table, words, header, _State())[0][0].header == ""


def test_structured_table_splits_groups_and_keeps_uppercase_data():
    table, words = _table(
        [["A", "1"], ["MASS GROUP", ""], ["Empty", "143 kg"], ["BANH XE", ""], ["48V 3500W", ""]]
    )
    tables, _ = _table_blocks(table, words, None, _State(chapter="CHAPTER"))
    assert [(t.header, t.rows) for t in tables] == [
        ("CHAPTER", ["A | 1"]),
        ("CHAPTER\nMASS GROUP", ["Empty | 143 kg"]),
        ("CHAPTER\nBANH XE", ["48V 3500W"]),
    ]


def test_structured_table_heading_row_becomes_context_not_chunk():
    table, words = _table([["9.2. Specs", ""], ["Power", "90 km/h"], ["7.2. Next", ""]])
    state = _State(chapter="CHAPTER")
    tables, _ = _table_blocks(table, words, None, state)
    assert [(t.header, t.rows) for t in tables] == [("CHAPTER\n9.2. Specs", ["Power | 90 km/h"])]
    assert state.context() == "CHAPTER\n7.2. Next"


def test_structured_table_parallel_columns_split_into_records():
    table, words = _table([["Code", "Desc", "Code", "Desc"], ["10", "Throttle", "55", "DC-DC"]])
    assert _table_blocks(table, words, None, _State())[0][0].rows == [
        "Code: 10; Desc: Throttle",
        "Code: 55; Desc: DC-DC",
    ]


def test_records_only_splits_when_first_column_repeats():
    assert _records([]) == [[]]
    values = [("a", "1"), ("b", "2"), ("b", "3")]
    assert _records(values) == [values]


def test_structured_table_spanning_cell_is_label_not_column():
    table, words = _table([["No", "A", "B", "C"], ["1", "KT", "BT", "TT"], ["2", "x", "", ""]])
    wide = pymupdf.Rect(80, 40, 260, 60)
    table.rows[2][1:] = [wide, None, None]
    words[-1] = (*wide, "x every 1000 km", 2, 1, 0)
    assert _table_blocks(table, words, None, _State())[0][0].rows[1] == "x every 1000 km: No: 2"


def test_heading_depth_rejects_steps_toc_and_numbers():
    assert _heading_depth("3.5. Smart Key") == 2
    assert _heading_depth("9.1.3. Ma khoa") == 3
    assert _heading_depth("5. THONG TIN") == 1
    assert _heading_depth("1. Bam nut khoi dong") is None
    assert _heading_depth("3.5. Smart Key ........ 21") is None
    assert _heading_depth("1.000 km dau tien") is None


def test_structured_headings_keep_parents_and_replace_siblings():
    state = _State(chapter="CHAPTER")
    state.enter_heading(2, "9.1. A")
    state.enter_heading(3, "9.1.1. B")
    state.enter_heading(3, "9.1.2. C")
    assert state.context() == "CHAPTER\n9.1. A\n9.1.2. C"
    state.enter_heading(2, "9.2. D")
    assert state.context() == "CHAPTER\n9.2. D"


def test_structured_empty_heading_is_returned_when_replaced():
    state = _State()
    assert state.enter_heading(2, "4.3. Parent") == ""
    assert state.enter_heading(3, "4.3.1. Figure only") == ""
    assert state.enter_heading(3, "4.3.2. Next") == "4.3.1. Figure only"
    state.context()  # Đã có nội dung
    assert state.enter_heading(3, "4.3.3. Later") == ""


def test_structured_table_keeps_text_outside_cells():
    table, words = _table([["Key", "Value"]])
    table = Table(pymupdf.Rect(20, 0, 300, 60), table.rows, [])
    words.append((22, 40, 60, 50, "Outside", 9, 0, 0))
    words.append((62, 40, 90, 50, "text", 9, 0, 1))
    assert _table_blocks(table, words, None, _State())[0][0].rows == ["Key | Value", "Outside text"]


def test_structured_chunker_repeats_header_and_splits_at_sentence(pdf_file, make_document):
    table = TextBlock(header="SOC | LED1", rows=[f"row {i:02d} padding" for i in range(4)])
    sentences = "First sentence is long here. Second sentence is long here."
    long_text = TextBlock(header="", rows=[sentences])
    parsed = ParsedDocument(
        document=make_document(pdf_file),
        pages=[PageText(page=1, text="x", blocks=[table, long_text])],
    )
    chunks = StructuredChunker(chunk_size=45, chunk_overlap=0).chunk(parsed)
    assert [c.text.count("row") for c in chunks[:2]] == [2, 2]
    assert all(c.text.startswith("SOC | LED1\n") for c in chunks[:2])
    assert [c.text for c in chunks[2:]] == [
        "First sentence is long here.",
        "Second sentence is long here.",
    ]
    assert {c.chunker for c in chunks} == {"structured"} and {c.page_start for c in chunks} == {1}


def test_structured_chunker_falls_back_to_windows_without_blocks(pdf_file, make_document):
    parsed = ParsedDocument(
        document=make_document(pdf_file), pages=[PageText(page=1, text="abcdef")]
    )
    assert [c.text for c in StructuredChunker(chunk_size=4, chunk_overlap=0).chunk(parsed)] == [
        "abcd",
        "ef",
    ]


def test_structured_chunker_hash_differs_from_fixed():
    assert StructuredChunker().config_hash() != FixedSizeChunker().config_hash()


def test_margin_pattern_merges_numbering_but_not_values():
    assert _pattern("Mục lục.1") == _pattern("Mục lục.2") == "Mục lục."
    assert _pattern("100.000 km") != _pattern("200.000 km")
    assert _pattern("2,3 bar") != _pattern("2,5 bar")
    assert _is_page_number("12") and _is_page_number("1#")
    assert not _is_page_number("12/2024") and not _is_page_number("100.000 km")
