from decimal import Decimal

import pytest
import yaml

from scripts import tool_data
from src.domain.documents import Document
from src.domain.structured import ReviewedBundle
from src.ingestion.facts import specs as extract_specs

DOC = Document(
    doc_id="vinfast-vf8-2026-manual-vi",
    title="HDSD VF 8",
    source_uri="https://om.vinfastauto.com/vi_vn/detail?car=VF8&year=2026",
    format="html",
    doc_type="manual",
    model="VF 8",
    checksum_sha256="a" * 64,
    retrieved_at="2026-11-10T09:59:31+07:00",
)

HTML = """
<article data-id="1" data-chapter="Thông số kỹ thuật" data-title="Dầu mỡ và phụ tùng">
  <p>Kích thước</p><table><tr><td>Mô tả</td><td>Chi tiết</td></tr>
  <tr><td>Chiều dài xe</td><td>9999</td></tr></table>
</article>
<article data-id="7" data-chapter="Thông số kỹ thuật" data-title="Thông số kỹ thuật thiết kế">
  <p>Kích thước bên ngoài</p>
  <table>
    <tr><th>Mục</th><th>Mô tả</th><th>Kích thước (mm)</th></tr>
    <tr><td rowspan="3"></td><td>Chiều dài xe</td><td>4750</td></tr>
    <tr><td>Chiều rộng không gương</td><td>1934</td></tr>
    <tr><td>Khoảng sáng gầm xe</td><td>175 (CATL Battery) 179 (SDI battery)</td></tr>
  </table>
  <p>PIn CATL</p>
  <table>
    <tr><td>Mô tả</td><td>Phiên bản</td><td>Trọng lượng (kg)</td></tr>
    <tr><td rowspan="2">Trọng lượng bản thân ô tô (AWD)</td><td>ECO</td><td>2455</td></tr>
    <tr><td>PLUS</td><td>2520</td></tr>
    <tr><td>Tải trọng</td><td></td><td>450</td></tr>
  </table>
  <p>Người lái xe và thêm một hành khách</p>
  <table>
    <tr><td>Mô tả</td><td>Tổng trọng lượng (kg)</td></tr>
    <tr><td>Tải trọng cho phép của xe</td><td>450</td></tr>
  </table>
  <p>Pin điện áp cao -SDI</p>
  <table>
    <tr><td>Mô tả</td><td>Chi tiết</td></tr>
    <tr><td>Điện áp danh định</td><td>~400 V</td></tr>
    <tr><td>Dung lượng sử dụng</td><td>82 kWh</td></tr>
    <tr><td>Nhiệt độ hoạt động</td><td>0 ~ 55 độ C</td></tr>
  </table>
  <p>LIMO GREEN</p>
  <table>
    <tr><td>Mô tả</td><td>Chi tiết</td></tr>
    <tr><td>Kích cỡ</td><td>235/55 R18</td></tr>
  </table>
  <table><tr><td>Chữ cái/Biểu tượng</td><td>Tốc độ tối đa</td></tr>
    <tr><td>M</td><td>130 km/h</td></tr></table>
</article>
"""


def by_attribute(specs):
    return {(s.attribute, s.variant): s for s in specs}


def test_extract_reads_only_spec_article_and_keeps_source():
    specs, report = extract_specs.extract(DOC, HTML)
    found = by_attribute(specs)

    assert report["article"] == "7"
    assert found[("length", None)].value_num == Decimal("4750")
    assert found[("length", None)].unit == "mm"
    assert found[("width_without_mirrors", None)].value_num == Decimal("1934")
    assert found[("length", None)].source_locator.endswith("#article-7/table-0/row-0")
    assert found[("length", None)].source_quote == "Kích thước bên ngoài | Chiều dài xe | 4750"
    assert len(report["skipped"]) == 2  # bảng ví dụ tính tải và bảng ký hiệu tốc độ


def test_version_column_and_battery_heading_become_variant():
    found = by_attribute(extract_specs.extract(DOC, HTML)[0])

    assert found[("curb_weight", "ECO; Pin CATL")].value_num == Decimal("2455")
    assert found[("curb_weight", "PLUS; Pin CATL")].unit == "kg"
    assert found[("payload", "Pin CATL")].value_num == Decimal("450")
    assert found[("battery_usable_capacity", "Pin SDI")].unit == "kWh"


def test_ambiguous_values_stay_text_and_are_reported():
    specs, report = extract_specs.extract(DOC, HTML)
    found = by_attribute(specs)

    clearance = found[("ground_clearance", None)]
    assert clearance.value_num is None
    assert clearance.value_text == "175 (CATL Battery) 179 (SDI battery)"
    assert any(item.startswith("ground_clearance:") for item in report["split"])
    # Giá trị xấp xỉ không bị làm tròn thành số.
    assert found[("battery_nominal_voltage", "Pin SDI")].value_text == "~400 V"
    assert any("Nhiệt độ hoạt động" in item for item in report["unmapped"])


def test_tire_table_named_after_model_is_detected_by_tire_size():
    found = by_attribute(extract_specs.extract(DOC, HTML)[0])

    assert found[("tire_size", None)].value_text == "235/55 R18"


def test_parse_value_units():
    assert extract_specs.parse_value("37,23 kWh", None) == {
        "value_num": Decimal("37.23"),
        "unit": "kWh",
    }
    assert extract_specs.parse_value("130 km/giờ", None)["unit"] == "km/h"
    assert extract_specs.parse_value("165", "mm") == {"value_num": Decimal("165"), "unit": "mm"}
    assert extract_specs.parse_value("40.07°±2°", None) == {"value_text": "40.07°±2°"}


def test_main_writes_bundle_that_validates(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    html_dir = data_dir / "processed" / "manuals" / "html"
    html_dir.mkdir(parents=True)
    (html_dir / f"{DOC.doc_id}.html").write_text(HTML, encoding="utf-8")
    (data_dir / "manifest").mkdir()
    manifest = data_dir / "manifest" / "vf8-manual.yaml"
    manifest.write_text(
        yaml.safe_dump({"sources": [DOC.model_dump(mode="json", exclude_none=True)]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(tool_data, "get_settings", lambda: type("S", (), {"data_dir": data_dir})())

    assert tool_data.main(["specs"]) == 0  # mặc định: manifest HDSD trong data_dir/manifest

    # Bundle sinh ra ở raw/specs (không commit); REPORT.md ở reviewed/specs.
    payload = yaml.safe_load((data_dir / "raw" / "specs" / f"{DOC.doc_id}.yaml").read_text())
    bundle = ReviewedBundle.model_validate(payload)
    assert bundle.reviewed_by == extract_specs.PENDING_REVIEWER
    assert bundle.checksum_sha256 == DOC.checksum_sha256
    assert {s.attribute for s in bundle.specs} >= {"length", "curb_weight", "tire_size"}
    report = (data_dir / "reviewed" / "specs" / "REPORT.md").read_text()
    assert "Cần tách tay" in report
    # Độ phủ: length có số, ground_clearance chỉ có ô nhiều giá trị, top_speed không có.
    row = next(line for line in report.splitlines() if line.startswith("| VF 8 |"))
    cells = dict(zip(tool_data.COVERAGE, row.strip("|").split("|")[2:], strict=True))
    assert cells["length"].strip() == "có"
    assert cells["width"].strip() == "có"
    assert cells["ground_clearance"].strip() == "tách tay"
    assert cells["top_speed"].strip() == "—"


def test_coverage_lists_catalog_models_without_manual():
    lines = tool_data.coverage_lines({}, ["VF 8", "VF Wild"])

    assert lines[-1].endswith("VF 8, VF Wild")


def test_apply_fixes_splits_cells_and_maps_version_keys():
    specs, _ = extract_specs.extract(DOC, HTML)
    fixes = {
        "splits": {
            DOC.doc_id: {
                "article-7/table-0/row-2": [
                    {"variant": "Pin CATL", "value_num": 175, "unit": "mm"},
                    {"variant": "Pin SDI", "value_num": 179, "unit": "mm"},
                ]
            }
        },
        "version_keys": {
            DOC.doc_id: {
                "ECO; Pin CATL": ["vinfast-vf-8-eco-pin-catl"],
                "Pin CATL": ["vinfast-vf-8-eco-pin-catl", "vinfast-vf-8-plus-pin-catl"],
            }
        },
    }
    fixed = extract_specs.apply_fixes(DOC.doc_id, specs, fixes)
    clearance = [s for s in fixed if s.attribute == "ground_clearance"]

    # Pin CATL → 2 phiên bản CATL; Pin SDI không có key, giữ một dòng không version_key.
    assert sorted((s.version_key, s.value_num) for s in clearance if s.variant == "Pin CATL") == [
        ("vinfast-vf-8-eco-pin-catl", Decimal("175")),
        ("vinfast-vf-8-plus-pin-catl", Decimal("175")),
    ]
    sdi = [s for s in clearance if s.variant == "Pin SDI"]
    assert [(s.version_key, s.value_text) for s in sdi] == [(None, None)]
    assert all(s.raw_value == "175 (CATL Battery) 179 (SDI battery)" for s in clearance)
    # Khớp đúng tên biến thể: ECO; Pin CATL chỉ gán bản ECO, không nhận key của "Pin CATL".
    eco = [s for s in fixed if s.attribute == "curb_weight" and s.variant == "ECO; Pin CATL"]
    assert [s.version_key for s in eco] == ["vinfast-vf-8-eco-pin-catl"]


def test_apply_fixes_rejects_stale_locator():
    specs, _ = extract_specs.extract(DOC, HTML)

    with pytest.raises(ValueError, match="không còn"):
        extract_specs.apply_fixes(DOC.doc_id, specs, {"splits": {DOC.doc_id: {"x/y": []}}})
