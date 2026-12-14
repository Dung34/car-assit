import json
import unicodedata

import pytest

from scripts.fetch_om import bundle, section
from src.ingestion.chunkers.structured import StructuredChunker
from src.ingestion.errors import IngestionError
from src.ingestion.figures.om_html import read_icons
from src.ingestion.parsers.om_html import ICON, OmHtmlParser
from src.ingestion.validate import validate_parsed

BODY = """
<p class="Detail-Heading" id="a">Khóa xe</p>
<p class="Image"><img src="x.png" alt="inline" /></p>
<p class="Detail">Nhấn <img src="y.png" alt="inline" /> để khóa.</p>
<section class="warning-part">
<p class="Warning"><span>CẢNH BÁO<br /></span>Không để trẻ em.</p></section>
<p class="Sub-Section">Chỉ có hình</p>
<p class="Sub-Section">Thông số</p>
<table><tbody><tr><td><p><img src="i.png" /></p></td>
<td><p>Dài</p></td><td><p>3190 mm</p></td></tr></tbody></table>
<ol class="List" start="3"><li>Bước ba</li><li><p>Bước bốn</p></li></ol>
<ul class="Points"><li>Ý một</li></ul>
"""


def _write(tmp_path):
    path = tmp_path / "doc.html"
    path.write_text(
        f'<article data-id="11" data-chapter="Chương &amp; A" data-title="Mục">{BODY}</article>\n',
        encoding="utf-8",
    )
    return path


def _doc(path, make_document):
    return make_document(path).model_copy(update={"format": "html"})


def test_article_becomes_section_with_evidence_unit(tmp_path, make_document):
    path = _write(tmp_path)
    parsed = OmHtmlParser().parse(path, _doc(path, make_document))
    page = parsed.pages[0]
    assert page.page is None and page.section_id == "om-11"
    assert page.section_path == ["Chương & A", "Mục"]
    assert validate_parsed(parsed) == []
    chunks = StructuredChunker().chunk(parsed)
    assert all(c.section_id == "om-11" for c in chunks)


def test_headings_warnings_tables_and_lists(tmp_path, make_document):
    path = _write(tmp_path)
    blocks = OmHtmlParser().parse(path, _doc(path, make_document)).pages[0].blocks
    assert blocks[0].header == "Mục\nKhóa xe"
    assert blocks[0].rows == [f"Nhấn {ICON} để khóa."]
    assert blocks[1].rows == ["CẢNH BÁO Không để trẻ em."]
    table = next(b for b in blocks if "Dài | 3190 mm" in b.rows)
    assert table.header == "Mục\nKhóa xe\nThông số"
    rows = [row for b in blocks for row in b.rows]
    assert "Chỉ có hình" in rows  # Đề mục không có nội dung vẫn là dữ liệu nguồn
    orphan = next(b for b in blocks if "Chỉ có hình" in b.rows)
    assert orphan.header == "Mục\nKhóa xe\nChỉ có hình"
    assert "Chỉ có hình" not in table.rows
    assert ["3. Bước ba", "4. Bước bốn", "- Ý một"] == rows[-3:]


def test_file_without_articles_is_rejected(tmp_path, make_document):
    path = tmp_path / "doc.html"
    path.write_text("<p>x</p>", encoding="utf-8")
    with pytest.raises(IngestionError, match="article"):
        OmHtmlParser().parse(path, _doc(path, make_document))


def test_bundle_writes_one_article_per_section(tmp_path):
    data = {"data": [{"name": "Ch", "childs": [{"id": 5, "name": "Mục", "html": "<p>x</p>"}]}]}
    assert section(data, 5) == ("Ch", "Mục", "<p>x</p>")
    (tmp_path / "5.json").write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "doc.html"
    assert bundle(tmp_path, data, out) == 1
    assert 'data-id="5"' in out.read_text(encoding="utf-8")


def test_bundle_skips_section_empty_at_source(tmp_path):
    data = {"data": [{"name": "Ch", "childs": [{"id": 6, "name": "Trống", "html": None}]}]}
    (tmp_path / "6.json").write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "doc.html"
    assert section(data, 6) == ("Ch", "Trống", "")
    assert bundle(tmp_path, data, out) == 0


def test_header_cells_become_their_own_row(tmp_path, make_document):
    path = tmp_path / "doc.html"
    table = (
        "<table><tr><th>Vị trí</th><th>Thông số (mm)</th></tr>"
        "<tr><td>A</td><td>4300</td></tr></table>"
    )
    path.write_text(f'<article data-id="1" data-chapter="C" data-title="T">{table}</article>')
    rows = OmHtmlParser().parse(path, _doc(path, make_document)).pages[0].blocks[0].rows
    assert rows == ["Vị trí | Thông số (mm)", "A | 4300"]


def test_titles_are_nfc_in_headers_and_unusual_line_breaks_keep_articles_whole(
    tmp_path, make_document
):
    title = unicodedata.normalize("NFD", "Khóa xe")
    path = tmp_path / "doc.html"
    path.write_text(
        f'<article data-id="1" data-chapter="C" data-title="{title}"><p>một hai</p></article>\n'
        '<article data-id="2" data-chapter="C" data-title="Sau"><p>ba</p></article>\n',
        encoding="utf-8",
    )
    pages = OmHtmlParser().parse(path, _doc(path, make_document)).pages
    assert pages[0].blocks[0].header == "Khóa xe"
    assert pages[0].section_path == ["C", "Khóa xe"]
    assert [p.text for p in pages] == ["một hai", "ba"]  # Bài thứ hai không bị cắt lệch


def test_inline_icon_with_id_keeps_its_place(tmp_path, make_document):
    path = tmp_path / "doc.html"
    body = (
        '<p class="Detail">Biểu tượng TPMS <img id="item1_2" src="https://x/item1_2.png" /> '
        'sẽ hiện.</p><p class="Detail"><img id="item3_4" src="https://x/item3_4.png" /></p>'
    )
    path.write_text(f'<article data-id="1" data-chapter="C" data-title="M">{body}</article>')
    rows = OmHtmlParser().parse(path, _doc(path, make_document)).pages[0].blocks[0].rows
    assert rows == ["Biểu tượng TPMS [biểu tượng:item1_2] sẽ hiện."]  # Ảnh đứng riêng thì bỏ
    assert read_icons(path.read_text()) == {
        "item1_2": "https://x/item1_2.png",
        "item3_4": "https://x/item3_4.png",
    }
