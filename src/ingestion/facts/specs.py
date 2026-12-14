"""Bảng "Thông số kỹ thuật" trong HDSD HTML → dòng `Spec`; áp chỉnh tay ở fixes.yaml.

Không ghi DB hay file; CLI ở `scripts.tool_data specs` (docs/FACTS.md mục 1). Không đoán: ô có
nhiều số (theo phiên bản/pin) giữ nguyên dạng chữ trong value_text.
"""

from __future__ import annotations

import re
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path

from src.domain.documents import Document
from src.domain.structured import Spec

EXTRACTOR = "manual-specs-v1"
PENDING_REVIEWER = "chua-duyet"
CHAPTER = "Thông số kỹ thuật"
MAX_HEADING_CHARS = 80

# Nhóm mục theo tiêu đề đứng trước bảng; thứ tự quan trọng (12V trước pin, dự phòng trước lốp).
GROUPS = [
    ("battery_12v", r"12\s*v"),
    ("battery", r"\bpin\b|ắc quy|điệp áp cao|điện áp cao"),
    ("motor", r"động cơ"),
    ("performance", r"hiệu suất|động lực học"),
    ("brake", r"phanh"),
    ("steering", r"lái|vô lăng"),
    ("suspension", r"treo"),
    ("hvac", r"điều hòa|đều hòa"),
    ("spare_tire", r"dự phòng"),
    ("tire", r"lốp|bánh xe|vành|la zăng"),
    ("dimensions", r"kích thước"),
    ("weight", r"trọng lượng|cân nặng|khối lượng|weight"),
]
# Bảng ví dụ tính tải, bảng ký hiệu tốc độ lốp, bảng vành: không phải thông số của xe.
SKIP_SECTION = re.compile(r"^(người lái|tài xế)", re.I)
SKIP_HEADER = re.compile(r"^(ký hiệu|chữ cái|đường kính)", re.I)

# (nhóm, mẫu nhãn, attribute); trong cùng nhóm, dòng đầu tiên khớp được dùng.
RULES = [
    ("dimensions", r"chiều dài cơ sở|khoảng cách trục", "wheelbase"),
    ("dimensions", r"chiều dài đầu", "front_overhang"),
    ("dimensions", r"chiều dài đuôi", "rear_overhang"),
    ("dimensions", r"^chiều dài", "length"),
    ("dimensions", r"^chiều cao", "height"),
    ("dimensions", r"chiều rộng bánh|v[ệế]t bánh|rãnh", "track_width"),
    ("dimensions", r"chiều rộng.*(gồm|có).*không|chiều rộng.*không.*(gồm|có)", "width"),
    ("dimensions", r"chiều rộng.*không", "width_without_mirrors"),
    ("dimensions", r"chiều rộng.*(gồm|có).*gương", "width_with_mirrors"),
    ("dimensions", r"^chiều rộng", "width"),
    ("dimensions", r"khoảng sáng gầm|ground clearance", "ground_clearance"),
    ("weight", r"nóc", "roof_load"),
    ("weight", r"tải tr[oọ]ng|sức chứa", "payload"),
    ("weight", r"trọng lượng|khối lượng", "curb_weight"),
    ("motor", r"công suất định mức", "motor_power_rated"),
    ("motor", r"công suất|max\.? power", "motor_power_max"),
    ("motor", r"mô[ -]?men xoắn định mức", "motor_torque_rated"),
    ("motor", r"mô[ -]?men xoắn", "motor_torque_max"),
    ("motor", r"^kiểu loại", "motor_model"),
    ("motor", r"^(loại|kiểu)", "motor_type"),
    ("motor", r"làm mát", "motor_cooling"),
    ("motor", r"điện áp hoạt động|điện áp vận hành", "motor_operating_voltage"),
    ("motor", r"điện áp (danh|định)", "motor_nominal_voltage"),
    ("performance", r"tốc độ", "top_speed"),
    ("performance", r"dốc", "max_gradeability"),
    ("battery", r"^loại$", "battery_type"),
    ("battery", r"khả dụng|sử dụng|dùng được", "battery_usable_capacity"),
    ("battery", r"dung lượng.*danh định", "battery_nominal_capacity"),
    ("battery", r"^dung lượng", "battery_capacity"),
    ("battery", r"điện áp (danh|định)", "battery_nominal_voltage"),
    ("battery", r"sạc nhanh", "fast_charge_power"),
    ("battery", r"làm mát", "battery_cooling"),
    ("battery_12v", r"định mức|dung lượng", "battery_12v_capacity"),
    ("battery_12v", r"điện áp", "battery_12v_voltage"),
    ("brake", r"phanh trước", "brake_front"),
    ("brake", r"phanh sau", "brake_rear"),
    ("brake", r"phanh (đỗ|tay)", "parking_brake"),
    ("brake", r"^(tổng quan|tổng thể|chung|khái quát|cài đặt chung|loại)$", "brake_type"),
    ("steering", r"đường kính quay đầu", "turning_diameter"),
    ("steering", r"^loại$", "steering_type"),
    ("steering", r"góc quay.*trong", "steering_angle_inner"),
    ("steering", r"góc quay.*ngoài", "steering_angle_outer"),
    ("suspension", r"trước", "suspension_front"),
    ("suspension", r"sau", "suspension_rear"),
    ("hvac", r"chất làm lạnh|môi chất|gas", "refrigerant"),
    ("spare_tire", r"kích (thước|cỡ)|^size$|^thông số$", "spare_tire_size"),
    ("tire", r"kích (thước|cỡ)|^size$|^thông số$", "tire_size"),
    ("tire", r"chỉ số.*tải", "tire_load_index"),
    ("tire", r"tải (trọng )?(tối đa|lớn nhất)|chịu tải", "tire_max_load"),
    ("tire", r"tốc độ", "tire_speed_rating"),
]
# Thuộc tính kỳ vọng một số; còn ở dạng chữ thì đưa vào báo cáo để tách tay.
NUMERIC = {
    "length", "height", "width", "width_with_mirrors", "width_without_mirrors", "wheelbase",
    "ground_clearance", "front_overhang", "rear_overhang", "curb_weight", "payload", "roof_load",
    "motor_power_max", "motor_power_rated", "motor_torque_max", "motor_torque_rated",
    "top_speed", "battery_usable_capacity", "battery_nominal_capacity", "battery_capacity",
    "battery_nominal_voltage", "battery_12v_capacity", "turning_diameter",
}  # fmt: skip
UNITS = {
    "mm": "mm", "m": "m", "kg": "kg", "kw": "kW", "kwh": "kWh", "ah": "Ah", "v": "V",
    "vdc": "V", "nm": "Nm", "n.m": "Nm", "km/h": "km/h", "km/giờ": "km/h", "%": "%",
}  # fmt: skip
NUMBER = re.compile(r"(\d+(?:[.,]\d+)?)\s*([a-zA-Zà-ỹ%/.]*?)\.?")
BATTERY = re.compile(r"\b(CATL|SDI)\b", re.I)
TIRE_SIZE = re.compile(r"\d{3}/\d{2}\s?R\d{2}")


class SpecArticle(HTMLParser):
    """Gom bảng (đã trải ô gộp) cùng tiêu đề ngắn đứng ngay trước bảng trong bài thông số."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.article_id: str | None = None
        self.tables: list[tuple[str, list[list[str]]]] = []
        self._inside = False
        self._heading = ""
        self._text: list[str] = []
        self._rows: list[list[tuple[str, int, int]]] | None = None
        self._row: list[tuple[str, int, int]] | None = None
        self._cell: list[str] | None = None
        self._span = (1, 1)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        if tag == "article":
            self._inside = self.article_id is None and _is_spec_article(found)
            if self._inside:
                self.article_id = found.get("data-id") or ""
        if not self._inside:
            return
        if tag == "table":
            self._flush()
            self._rows = []
        elif tag == "tr" and self._rows is not None:
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = []
            self._span = int(found.get("rowspan") or 1), int(found.get("colspan") or 1)
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")
        elif tag in {"p", "div", "h1", "h2", "h3", "h4", "li", "br"} and self._cell is None:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if not self._inside:
            return
        if tag in {"td", "th"} and self._cell is not None and self._row is not None:
            self._row.append((" ".join("".join(self._cell).split()), *self._span))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._rows is not None:
            self._rows.append(self._row)
            self._row = None
        elif tag == "table" and self._rows is not None:
            if self._rows:
                self.tables.append((self._heading, expand_table(self._rows)))
            self._rows = None
        elif tag == "article":
            self._flush()
            self._inside = False
        elif tag in {"p", "div", "h1", "h2", "h3", "h4", "li"} and self._cell is None:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._inside:
            (self._cell if self._cell is not None else self._text).append(data)

    def _flush(self) -> None:
        text = " ".join("".join(self._text).split())
        self._text = []
        if text and len(text) <= MAX_HEADING_CHARS:
            self._heading = text


def _is_spec_article(attrs: dict) -> bool:
    return attrs.get("data-chapter") == CHAPTER and (attrs.get("data-title") or "").startswith(
        CHAPTER
    )


def group_of(heading: str) -> str | None:
    text = heading.casefold()
    return next((name for name, pattern in GROUPS if re.search(pattern, text)), None)


def table_group(heading: str, rows: list[list[str]]) -> str | None:
    """Nhóm theo dòng tiêu đề bảng trước (vd. "Trọng lượng (kg)" dưới mục "Pin CATL"),
    rồi tới tiêu đề mục; mục mang tên xe mà có cỡ lốp thì là bảng lốp."""
    header = group_of(" ".join(rows[0][1:]))
    if header in {"weight", "dimensions"}:
        return header
    if group := group_of(heading):
        return group
    if any(TIRE_SIZE.search(cell) for row in rows for cell in row):
        return "tire"
    return None


def attribute_of(group: str | None, label: str) -> str | None:
    text = " ".join(label.casefold().split())
    for rule_group, pattern, name in RULES:
        if rule_group == group and re.search(pattern, text):
            return name
    return None


def parse_value(raw: str, header_unit: str | None) -> dict:
    """Một số + đơn vị → value_num; còn lại giữ nguyên chữ (không tách nhiều giá trị)."""
    match = NUMBER.fullmatch(raw.strip())
    unit = UNITS.get(match[2].casefold()) if match and match[2] else header_unit
    if match and (not match[2] or unit):
        return {"value_num": Decimal(match[1].replace(",", ".")), "unit": unit}
    return {"value_text": raw}


def header_unit(header: str) -> str | None:
    found = re.search(r"\(([^)]+)\)", header)
    return UNITS.get(found[1].strip().casefold()) if found else None


def table_rows(heading: str, rows: list[list[str]]):
    """Sinh (label, raw, unit tiêu đề, phiên bản) cho từng dòng dữ liệu của một bảng."""
    first = [cell.casefold() for cell in rows[0]]
    words = ("mô tả", "mục", "item", "vị trí", "thông số kỹ thuật")
    has_header = any(word in cell for cell in first for word in words)
    if has_header and len(first) >= 2 and first[0] in {"mục", "item", "vị trí"}:
        label_col = 1
    elif has_header and any("thông số kỹ thuật" == cell for cell in first[:2]):
        label_col = first.index("thông số kỹ thuật")
    else:
        label_col = 0
    version_col = next((i for i, cell in enumerate(first) if "phiên bản" in cell), None)
    width = max(map(len, rows))
    value_col = next((i for i in range(label_col + 1, width) if i != version_col), None)
    unit = header_unit(rows[0][value_col]) if has_header and value_col is not None else None
    for row in rows[1:] if has_header else rows:
        if value_col is None or value_col >= len(row) or not row[value_col].strip():
            continue
        version = row[version_col].strip() if version_col is not None else ""
        yield row[label_col].strip(), row[value_col].strip(), unit, version


def variant_of(heading: str, version: str) -> str | None:
    parts = [] if version.casefold() in {"", "all"} else [version]
    if battery := BATTERY.search(heading):
        parts.append("Pin " + battery[1].upper())
    return "; ".join(parts) or None


def extract(doc: Document, html: str) -> tuple[list[Spec], dict]:
    """Trả về các dòng Spec và thống kê cho báo cáo (bảng bỏ qua, dòng chưa ánh xạ, ô cần tách)."""
    parser = SpecArticle()
    parser.feed(html)
    specs: list[Spec] = []
    report = {"article": parser.article_id, "skipped": [], "unmapped": [], "split": []}
    for table_no, (heading, rows) in enumerate(parser.tables):
        if SKIP_SECTION.match(heading) or SKIP_HEADER.match(rows[0][0]):
            report["skipped"].append(heading or rows[0][0])
            continue
        group = table_group(heading, rows)
        for row_no, (label, raw, unit, version) in enumerate(table_rows(heading, rows)):
            # Treo trước/sau có khi nằm ở tiêu đề mục ("Hệ thống treo trước | Loại").
            attribute = (
                attribute_of(group, label)
                or attribute_of(group_of(label), label)
                or (attribute_of(group, heading) if group == "suspension" else None)
            )
            quote = f"{heading} | {label} | {version + ' | ' if version else ''}{raw}"
            if attribute is None:
                report["unmapped"].append(quote)
                continue
            value = parse_value(raw, unit)
            if attribute in NUMERIC and "value_text" in value:
                report["split"].append(f"{attribute}: {quote}")
            specs.append(
                Spec(
                    model=doc.model,
                    attribute=attribute,
                    variant=variant_of(heading, version),
                    raw_value=raw,
                    source_locator=(
                        f"{doc.source_uri}#article-{parser.article_id}/table-{table_no}/row-{row_no}"
                    ),
                    source_quote=quote,
                    **value,
                )
            )
    return specs, report


def apply_fixes(doc_id: str, specs: list[Spec], fixes: dict) -> list[Spec]:
    """Tách ô nhiều giá trị và gán version_key theo fixes.yaml (đã duyệt tay)."""
    splits = (fixes.get("splits") or {}).get(doc_id) or {}
    keys = (fixes.get("version_keys") or {}).get(doc_id) or {}
    located = {spec.source_locator.split("#", 1)[1]: spec for spec in specs}
    if stale := sorted(set(splits) - set(located)):
        raise ValueError(f"{doc_id}: fixes.yaml trỏ tới dòng không còn: {', '.join(stale)}")
    fixed = []
    for spec in specs:
        rows = splits.get(spec.source_locator.split("#", 1)[1])
        base = spec.model_dump()
        replaced = (
            [Spec.model_validate({**base, "value_text": None, **row}) for row in rows]
            if rows
            else [spec]
        )
        for item in replaced:
            # Khớp đúng tên biến thể: "ECO; Pin SDI" không được nhận key của "ECO".
            mapped = keys.get(item.variant) if item.variant else None
            if not mapped:
                fixed.append(item)
                continue
            dumped = item.model_dump()
            fixed += [Spec.model_validate({**dumped, "version_key": k}) for k in mapped]
    return fixed


def manual_manifests(data_dir: Path) -> list[Path]:
    """Manifest HDSD mặc định: từng xe (*-manual.yaml) và manuals.yaml."""
    manifest_dir = data_dir / "manifest"
    shared = [path for path in [manifest_dir / "manuals.yaml"] if path.is_file()]
    return sorted(manifest_dir.glob("*-manual.yaml")) + shared


def expand_table(rows: list[list[tuple[str, int, int]]]) -> list[list[str]]:
    """Trải ô gộp để giữ đúng cột phiên bản và nhãn thông số khi xuất Markdown."""
    result: list[list[str]] = []
    pending: dict[int, tuple[str, int]] = {}
    for index, row in enumerate(rows):
        cells = {column: text for column, (text, _) in pending.items()}
        pending = {column: (text, left - 1) for column, (text, left) in pending.items() if left > 1}
        column = 0
        for text, rowspan, colspan in row:
            while column in cells:
                column += 1
            rowspan = rowspan or len(rows) - index
            for _ in range(colspan):
                cells[column] = text
                if rowspan > 1:
                    pending[column] = text, rowspan - 1
                column += 1
        if cells:
            result.append([cells.get(column, "") for column in range(max(cells) + 1)])
    return result
