"""Luồng brochure VLM với reader giả: kiểm chứng số, bố cục, checkpoint, trang lỗi, file kết quả."""

import csv
import io
import json

import pymupdf
import pytest

from src.ingestion.brochure.layout import analyze, page_markdown
from src.ingestion.brochure.pipeline import _settle, check_value, ingest_brochure
from src.ingestion.brochure.vlm import (
    Block,
    PageReading,
    SpecRow,
    SpecTable,
    TableBody,
    Usage,
    VLMError,
    Zone,
    ZoneTables,
)


class FakeReader:
    model = "fake-vlm"
    prompt_version = "brochure_page.v2"
    table_prompt_version = "brochure_tables.v1"
    thinking = "LOW"

    def __init__(self, readings: list[PageReading | Exception], zoom: list[ZoneTables] = ()):
        self.readings = readings
        self.zoom = list(zoom)
        self.calls = []
        self.zoom_calls = []

    def read_tables(self, png: bytes, *, text_layer: str):
        self.zoom_calls.append(text_layer)
        return self.zoom[len(self.zoom_calls) - 1], Usage(input_tokens=7, output_tokens=3)

    def read_page(
        self, png: bytes, *, previous_png: bytes | None, text_layer: str, light: bool = False
    ):
        assert png.startswith(b"\x89PNG")
        self.calls.append((previous_png is not None, text_layer))
        self.light_calls = [*getattr(self, "light_calls", []), light]
        reading = self.readings[len(self.calls) - 1]
        if isinstance(reading, Exception):
            raise reading
        return reading, Usage(input_tokens=10, output_tokens=5)


def _zone(zone_id: str, box=(0, 0, 1000, 1000)) -> Zone:
    return Zone(id=zone_id, kind="text", box_2d=list(box), description="")


def _block(block_id, text, *, type="paragraph", parent="", zone="z1", level=0) -> Block:
    return Block(id=block_id, zone_id=zone, type=type, level=level, parent_id=parent, text=text)


def _reading(*, blocks=(), tables=(), zones=None, continues=False) -> PageReading:
    return PageReading(
        layout_notes="",
        continues_previous=continues,
        zones=zones or [_zone("z1")],
        blocks=list(blocks),
        tables=list(tables),
    )


def _table(columns, *rows) -> SpecTable:
    return SpecTable(
        zone_id="z1",
        title="THÔNG SỐ",
        columns=columns,
        rows=[
            SpecRow(section="", label=label, values=values, footnote="") for label, values in rows
        ],
    )


@pytest.fixture
def pdf(tmp_path):
    document = pymupdf.open()
    page = document.new_page(width=600, height=400)
    page.insert_text((40, 60), "Chieu dai co so (mm) 2.075  Cong suat (kW) 30/40", fontsize=11)
    image_page = document.new_page(width=600, height=400)
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20), False)
    image_page.insert_image(image_page.rect, pixmap=pixmap)
    path = tmp_path / "demo.pdf"
    document.save(path)
    return path


def test_checks_numbers_and_writes_outputs(pdf, tmp_path):
    reader = FakeReader(
        [
            _reading(
                blocks=[
                    _block("b1", "Thông số", type="heading", level=1),
                    _block("b2", "VinFast | 01", type="page_furniture"),
                ],
                tables=[
                    _table(
                        ["ECO", "PLUS"],
                        ("Chiều dài cơ sở (mm)", ["2.075", "2.075"]),
                        ("Công suất (kW)", ["30", "35"]),
                        ("Loại pin", ["LFP"]),
                    )
                ],
            ),
            _reading(
                blocks=[_block("b1", "Mô men 110 Nm", type="highlight")],
                continues=True,
            ),
        ]
    )
    run = ingest_brochure(pdf, tmp_path / "out", reader)
    assert reader.calls[0][0] is False and reader.calls[0][1].startswith("Chieu dai")
    assert reader.calls[1] == (True, "")  # trang ảnh: có ảnh trang trước, không lớp chữ

    specs = json.loads((tmp_path / "out/specs.json").read_text(encoding="utf-8"))
    rows = specs["tables"][0]["rows"]
    assert [cell["check"] for cell in rows[0]["cells"]] == ["position_ok", "position_ok"]
    assert [cell["check"] for cell in rows[1]["cells"]] == ["position_ok", "not_in_text_layer"]
    assert {cell["reads"] for cell in rows[0]["cells"]} == {"single"}
    assert rows[2]["flags"] == ["column_count"]
    layout = json.loads((tmp_path / "out/layout.json").read_text(encoding="utf-8"))
    assert layout["pages"][1]["continues_previous"] is True
    assert layout["pages"][1]["blocks"][0]["check"] == "image_unverified"
    assert run["totals"]["column_count_flags"] == 1
    assert (tmp_path / "out/pages/001.zones.jpg").is_file()

    text = (tmp_path / "out/text.md").read_text(encoding="utf-8")
    assert "## Thông số" in text and "| Mục | Thông số | ECO | PLUS |" in text
    assert "VinFast | 01" not in text  # page_furniture bị bỏ
    assert "<!-- trang 2: tiếp nội dung trang trước -->" in text
    assert "## Trang 2" not in text
    csv_rows = list(csv.DictReader(io.StringIO((tmp_path / "out/specs.csv").read_text())))
    assert csv_rows[0]["column"] == "ECO" and csv_rows[0]["value"] == "2.075"


def test_checkpoint_reused_until_model_changes(pdf, tmp_path):
    readings = [_reading(blocks=[_block("b1", "A")]), _reading(blocks=[_block("b1", "B")])]
    ingest_brochure(pdf, tmp_path / "out", FakeReader(readings))
    again = FakeReader([])
    run = ingest_brochure(pdf, tmp_path / "out", again)
    assert again.calls == []
    assert {page["status"] for page in run["pages"]} == {"cached"}
    other = FakeReader(readings)
    other.model = "other-vlm"
    ingest_brochure(pdf, tmp_path / "out", other)
    assert len(other.calls) == 2


def test_failed_page_is_reported_and_retried(pdf, tmp_path):
    reader = FakeReader(
        [VLMError("HTTP 429"), VLMError("HTTP 429"), _reading(blocks=[_block("b1", "B")])]
    )  # đọc đầy đủ lỗi, đọc nhẹ cũng lỗi
    run = ingest_brochure(pdf, tmp_path / "out", reader)
    assert run["totals"]["failed_pages"] == 1
    assert run["pages"][0]["error"] == "HTTP 429"
    retry = FakeReader([_reading(blocks=[_block("b1", "A")])])
    run = ingest_brochure(pdf, tmp_path / "out", retry)
    assert len(retry.calls) == 1 and run["totals"]["failed_pages"] == 0


def test_check_value_without_numbers():
    assert check_value("Có", page=None) == "no_number"


def test_diagram_children_render_under_their_parent_regardless_of_order():
    reading = _reading(
        zones=[_zone("z1"), _zone("z2")],
        blocks=[
            _block("b1", "ĐẶT KHÁCH HÀNG LÀM TRỌNG TÂM", type="heading", level=1),
            _block("b2", "Chính sách bảo hành", type="diagram_node", parent="b1", zone="z2"),
            _block("b3", "Dịch vụ hậu mãi", type="diagram_node", parent="b1", zone="z2"),
            _block("b4", "Cam kết phụ tùng 24 giờ", type="diagram_node", parent="b3", zone="z2"),
            _block("b5", "Bảo hành xe 7 năm", type="diagram_node", parent="b2", zone="z2"),
        ],
    )
    lines, has_heading = page_markdown(analyze(reading, "", []))
    assert has_heading
    assert [line.strip() for line in lines if line.strip()] == [
        "## ĐẶT KHÁCH HÀNG LÀM TRỌNG TÂM",
        "- Chính sách bảo hành",
        "- Bảo hành xe 7 năm",
        "- Dịch vụ hậu mãi",
        "- Cam kết phụ tùng 24 giờ",
    ]
    assert lines[2] == "  - Bảo hành xe 7 năm"


def test_structure_errors_are_flagged_not_fatal():
    reading = _reading(
        zones=[_zone("z1", box=(500, 0, 100, 1000))],
        blocks=[
            _block("b1", "A", parent="b2"),
            _block("b2", "B", parent="b1"),
            _block("b3", "C", parent="missing", zone="z9"),
        ],
    )
    layout = analyze(reading, "", [])
    assert "bad_box:z1" in layout.flags
    assert "unknown_zone:b3" in layout.flags
    assert "unknown_parent:b3" in layout.flags
    assert any(flag.startswith("parent_cycle") for flag in layout.flags)
    lines, _ = page_markdown(layout)
    assert {"A", "B", "C"} <= {line.strip() for line in lines}


def test_omission_and_zone_gap_use_text_layer():
    layer = " ".join(f"từ{i}" for i in range(30))
    positions = [(890.0, 890.0, 910.0, 910.0, f"từ{i}") for i in range(30)]
    reading = _reading(zones=[_zone("z1", box=(0, 0, 200, 200))], blocks=[_block("b1", "từ0 từ1")])
    layout = analyze(reading, layer, positions)
    assert layout.coverage == pytest.approx(2 / 30, abs=0.001)
    assert {"text_omission", "zone_gap"} <= set(layout.flags)


def test_small_table_zone_is_reread_zoomed_and_compared(pdf, tmp_path):
    zone = Zone(id="z1", kind="spec_table", box_2d=[0, 0, 300, 600], description="")
    first = _table(["ECO", "PLUS"], ("Chiều dài cơ sở (mm)", ["2.075", "2.076"]))
    zoomed = TableBody(
        title="THÔNG SỐ",
        columns=["ECO", "PLUS"],
        rows=[
            SpecRow(
                section="", label="Chiều dài cơ sở (mm)", values=["2.075", "2.075"], footnote=""
            )
        ],
    )
    reader = FakeReader(
        [_reading(zones=[zone], tables=[first]), _reading(blocks=[_block("b1", "B")])],
        zoom=[ZoneTables(tables=[zoomed])],
    )
    run = ingest_brochure(pdf, tmp_path / "out", reader)
    assert len(reader.zoom_calls) == 1 and "2.075" in reader.zoom_calls[0]  # lớp chữ của vùng
    table = json.loads((tmp_path / "out/specs.json").read_text(encoding="utf-8"))["tables"][0]
    assert table["source"] == "zoom"
    assert [cell["raw"] for cell in table["rows"][0]["cells"]] == ["2.075", "2.075"]
    cells = table["rows"][0]["cells"]
    assert [cell["reads"] for cell in cells] == ["agree", "text_layer"]  # lớp chữ có 2.075
    assert cells[1]["alternatives"] == ["2.076"]
    assert run["totals"]["new_calls"] == 3
    again = FakeReader([])
    ingest_brochure(pdf, tmp_path / "out", again)
    assert again.calls == [] and again.zoom_calls == []


def test_image_page_conflict_is_settled_by_third_read(pdf, tmp_path):
    zone = Zone(id="z1", kind="spec_table", box_2d=[0, 0, 300, 600], description="")

    def body(value):
        row = SpecRow(section="", label="Quãng đường (km)", values=[value], footnote="")
        return TableBody(title="", columns=[""], rows=[row])

    first = SpecTable(zone_id="z1", **body("NEDC - 215").model_dump())
    reader = FakeReader(
        [_reading(blocks=[_block("b1", "A")]), _reading(zones=[zone], tables=[first])],
        zoom=[ZoneTables(tables=[body("NEDC - 210")]), ZoneTables(tables=[body("NEDC - 215")])],
    )
    run = ingest_brochure(pdf, tmp_path / "out", reader)  # trang 2 là trang ảnh
    cell = json.loads((tmp_path / "out/specs.json").read_text(encoding="utf-8"))["tables"][0][
        "rows"
    ][0]["cells"][0]
    assert (cell["raw"], cell["reads"], cell["alternatives"]) == (
        "NEDC - 215",
        "voted",
        ["NEDC - 210"],
    )
    assert len(reader.zoom_calls) == 2 and run["totals"]["new_calls"] == 4
    assert (tmp_path / "out/pages/002.z1.vote.json").is_file()


def test_settle_without_arbiter_keeps_primary_and_alternatives():
    assert _settle("Có", ["Có"], "x", ["Có"], 0, None) == ("Có", "agree", [])
    assert _settle("A", [None], "x", ["A"], 0, None) == ("A", "single", [])
    assert _settle("1", ["2"], "x", ["1"], 0, None) == ("1", "differ", ["2"])
    assert _settle("1", ["2", "3"], "x", ["1"], 0, None) == ("1", "conflict", ["2", "3"])


def test_settle_ignores_whitespace_differences():
    assert _settle("175 / 75R16", ["175/75R16"], "x", ["175 / 75R16"], 0, None)[1] == "agree"


def test_failed_full_read_falls_back_to_light_read_and_zone_tables(pdf, tmp_path):
    whole = Zone(id="z1", kind="spec_table", box_2d=[0, 0, 1000, 1000], description="")
    zoomed = TableBody(
        title="",
        columns=[""],
        rows=[SpecRow(section="", label="Chiều dài cơ sở (mm)", values=["2.075"], footnote="")],
    )
    reader = FakeReader(
        [VLMError("HTTP 503"), _reading(zones=[whole]), _reading(blocks=[_block("b1", "B")])],
        zoom=[ZoneTables(tables=[zoomed])],
    )
    run = ingest_brochure(pdf, tmp_path / "out", reader)
    assert reader.light_calls[:2] == [False, True]
    assert run["pages"][0]["status"] == "read" and "light_read" in run["pages"][0]["flags"]
    assert len(reader.zoom_calls) == 1  # vùng cả trang vẫn được đọc vì trang đọc nhẹ
    table = json.loads((tmp_path / "out/specs.json").read_text(encoding="utf-8"))["tables"][0]
    assert table["source"] == "zoom" and table["rows"][0]["cells"][0]["check"] == "position_ok"


def test_label_column_header_is_dropped_only_when_every_row_is_short():
    from src.ingestion.brochure.pipeline import _drop_label_header

    def table(columns, *values):
        rows = [SpecRow(section="", label="x", values=list(v), footnote="") for v in values]
        return TableBody(title="", columns=columns, rows=rows)

    shifted = table(["Phiên bản", "Eco", "Plus"], ["1", "2"], ["3", "4"])
    assert _drop_label_header(shifted).columns == ["Eco", "Plus"]
    bilingual = table(["Thông số / Specifications", "Eco", "Plus"], ["1", "2"])
    assert _drop_label_header(bilingual).columns == ["Eco", "Plus"]
    mixed = table(["Phiên bản", "Eco", "Plus"], ["1", "2"], ["3", "4", "5"])
    assert _drop_label_header(mixed).columns == ["Phiên bản", "Eco", "Plus"]


def test_missing_cell_does_not_shift_variant_columns(pdf, tmp_path):
    """ECO | PLUS chỉ đọc được một giá trị: giữ cột, gắn cờ thiếu ô, không thành PLUS=150."""
    reader = FakeReader(
        [
            _reading(tables=[_table(["ECO", "PLUS"], ("Công suất (kW)", ["150"]))]),
            _reading(blocks=[_block("b1", "B")]),
        ]
    )
    ingest_brochure(pdf, tmp_path / "out", reader)
    table = json.loads((tmp_path / "out/specs.json").read_text(encoding="utf-8"))["tables"][0]
    assert table["columns"] == ["ECO", "PLUS"]
    assert table["rows"][0]["flags"] == ["column_count"]
    assert [cell["column"] for cell in table["rows"][0]["cells"]] == ["ECO"]


def _zone_reads_fail(reader: FakeReader) -> FakeReader:
    def fail(png, *, text_layer):
        raise VLMError("HTTP 503")

    reader.read_tables = fail
    return reader


def test_failed_zone_read_without_fallback_table_is_reported(pdf, tmp_path):
    """Trang đọc nhẹ không có bảng, đọc vùng lỗi 503: thiếu bảng → báo lỗi."""
    whole = Zone(id="z1", kind="spec_table", box_2d=[0, 0, 1000, 1000], description="")
    reader = _zone_reads_fail(
        FakeReader(
            [VLMError("HTTP 503"), _reading(zones=[whole]), _reading(blocks=[_block("b1", "B")])]
        )
    )
    run = ingest_brochure(pdf, tmp_path / pdf.stem, reader)
    assert run["totals"]["missing_tables"] == 1
    assert "table_missing:z1" in run["pages"][0]["flags"]


def test_failed_zone_read_with_page_table_falls_back(pdf, tmp_path):
    zone = Zone(id="z1", kind="spec_table", box_2d=[0, 0, 300, 600], description="")
    first = _table(["ECO", "PLUS"], ("Chiều dài cơ sở (mm)", ["2.075", "2.075"]))
    reader = _zone_reads_fail(
        FakeReader([_reading(zones=[zone], tables=[first]), _reading(blocks=[_block("b1", "B")])])
    )
    run = ingest_brochure(pdf, tmp_path / "out", reader)
    assert run["totals"]["missing_tables"] == 0 and run["totals"]["tables"] == 1
    assert "zoom_failed:z1" in run["pages"][0]["flags"]
