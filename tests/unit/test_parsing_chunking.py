import unicodedata
from unittest.mock import Mock, patch

import pytest
from pypdf import PdfWriter

from src.domain.documents import Chunk, PageText, ParsedDocument
from src.domain.evaluation import Evidence
from src.domain.ports import Chunker, Parser
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.errors import IngestionError, UnsupportedFormatError
from src.ingestion.parsers.markdown import MarkdownParser
from src.ingestion.parsers.pdf import PDFParser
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
