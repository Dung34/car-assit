import pytest

from src.domain.documents import Document, ParsedDocument
from src.ingestion.brochure import parser as brochure_parser
from src.ingestion.brochure.parser import BrochureVLMParser, split_pages
from src.ingestion.chunkers.structured import StructuredChunker
from src.ingestion.errors import IngestionError

TEXT = """# vf5.pdf

<!-- trang 1 -->

<!-- trang 2 -->

## VF 5 CHẤT RIÊNG

Xe đô thị lý tưởng.

<!-- trang 3 -->

Chỉ có đoạn văn, không có tiêu đề.
"""

DOC = Document(
    doc_id="vf5-brochure-vi--2026-04",
    title="Brochure VF 5",
    source_uri="https://x/vf5.pdf",
    format="pdf",
    doc_type="spec_sheet",
    checksum_sha256="a" * 64,
    retrieved_at="2026-11-11T10:00:00+07:00",
)


def test_split_pages_keeps_page_numbers_and_first_heading():
    pages = split_pages(TEXT, 800)
    assert [p.page for p in pages] == [1, 2, 3]  # PDF giữ đủ trang, trang trống có text rỗng
    assert pages[0].text == ""
    assert pages[1].section_path == ["VF 5 CHẤT RIÊNG"] and "Xe đô thị" in pages[1].text
    assert pages[2].section_path == []


def test_split_pages_fills_pages_without_marker():
    pages = split_pages("<!-- trang 1 -->\nBìa\n<!-- trang 3 -->\n## Pin\nPin 37 kWh\n", 800)
    assert [(p.page, p.text) for p in pages] == [(1, "Bìa"), (2, ""), (3, "## Pin\nPin 37 kWh")]


def fake_ingest(failed, missing=0):
    def run(pdf, out_dir, reader):
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "text.md").write_text(TEXT, encoding="utf-8")
        return {"totals": {"failed_pages": failed, "missing_tables": missing}}

    return run


def test_parser_reads_vlm_output_into_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(brochure_parser, "ingest_brochure", fake_ingest(0))
    parsed = BrochureVLMParser(object(), tmp_path, 800).parse(tmp_path / "vf5.pdf", DOC)
    assert [p.page for p in parsed.pages] == [1, 2, 3]
    assert (tmp_path / DOC.doc_id / "text.md").is_file()


def test_parser_refuses_partial_reads(tmp_path, monkeypatch):
    monkeypatch.setattr(brochure_parser, "ingest_brochure", fake_ingest(2))
    with pytest.raises(IngestionError, match="2 trang"):
        BrochureVLMParser(object(), tmp_path, 800).parse(tmp_path / "vf5.pdf", DOC)


def test_parser_refuses_missing_tables(tmp_path, monkeypatch):
    monkeypatch.setattr(brochure_parser, "ingest_brochure", fake_ingest(0, missing=1))
    with pytest.raises(IngestionError, match="1 bảng"):
        BrochureVLMParser(object(), tmp_path, 800).parse(tmp_path / "vf5.pdf", DOC)


SPEC_PAGE = """<!-- trang 1 -->

## BẢNG THÔNG SỐ KỸ THUẬT

> (*) Quãng đường theo NEDC.

### KÍCH THƯỚC

| Mục | Thông số | Giá trị |
|---|---|---|
|  | Dài x rộng x cao (mm) | 3.967 x 1.723 x 1.579 |
|  | Chiều dài cơ sở (mm) | 2.514 |
|  | Khoảng sáng gầm (mm) | 160 |
<!-- trang 2: tiếp nội dung trang trước -->
|  | Tải trọng (kg) | 325 |

### Ghi chú

Thông số có thể thay đổi.
"""


def chunk_texts(markdown, chunk_size):
    chunker = StructuredChunker(chunk_size=chunk_size, chunk_overlap=0)
    pages = split_pages(markdown, chunk_size)
    return [c.text for c in chunker.chunk(ParsedDocument(document=DOC, pages=pages))]


def test_short_page_stays_one_chunk():
    assert chunk_texts(SPEC_PAGE, 2000) == [SPEC_PAGE.split("-->", 1)[1].strip()]


def test_long_page_cuts_spec_table_by_row_with_heading_and_columns():
    texts = chunk_texts(SPEC_PAGE, 160)
    columns = "| Mục | Thông số | Giá trị |\n|---|---|---|"
    context = f"## BẢNG THÔNG SỐ KỸ THUẬT\n### KÍCH THƯỚC\n{columns}"
    tables = [t for t in texts if "| Mục |" in t]
    assert len(tables) > 1 and all(t.startswith(context) for t in tables)
    rows = [line for t in tables for line in t.splitlines()[4:]]
    assert len(rows) == 4 and all(r.startswith("|  |") and r.endswith("|") for r in rows)
    assert texts[0] == "## BẢNG THÔNG SỐ KỸ THUẬT\n\n> (*) Quãng đường theo NEDC."
    assert texts[-1] == "### Ghi chú\n\nThông số có thể thay đổi."
    assert not any("<!--" in t for t in texts)
