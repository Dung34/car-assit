"""Kiểm tra bố cục VLM trả về và dựng markdown theo cây block, không gọi model.

- Cấu trúc: id trùng, zone/cha không tồn tại, vòng cha–con, box sai → cờ, block vẫn giữ (làm gốc).
- Độ phủ: tỉ lệ từ của lớp chữ PDF có mặt trong output → cờ `text_omission` khi thấp.
- Khoảng trống vùng: từ của lớp chữ nằm ngoài mọi box vùng → cờ `zone_gap` (VLM bỏ sót vùng).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from src.ingestion.brochure.pages import Word
from src.ingestion.brochure.vlm import Block, PageReading

MIN_COVERAGE = 0.9
MAX_OUTSIDE_RATIO = 0.1
MIN_WORDS = 20  # Trang ít chữ hơn: không chấm độ phủ/khoảng trống
BOX_MARGIN = 20  # Nới box (thang 0–1000) vì VLM khoanh box hơi chặt
_LIST_TYPES = {"list_item", "diagram_node", "highlight"}


@dataclass(frozen=True)
class PageLayout:
    roots: list[Block]  # Gốc theo thứ tự vùng rồi thứ tự block
    children: dict[str, list[Block]]
    flags: list[str]
    coverage: float | None  # None khi không có lớp chữ đủ dài
    outside_ratio: float | None


def words(text: str) -> list[str]:
    return re.findall(r"\w+", unicodedata.normalize("NFC", text).casefold())


def reading_text(reading: PageReading) -> str:
    parts = [block.text for block in reading.blocks]
    for table in reading.tables:
        parts += [table.title, *table.columns]
        for row in table.rows:
            parts += [row.section, row.label, *row.values, row.footnote]
    return " ".join(parts)


def analyze(reading: PageReading, text_layer: str, layer_words: list[Word]) -> PageLayout:
    """`layer_words`: từ của lớp chữ (thang 0–1000); rỗng khi trang ảnh."""
    flags: list[str] = []
    zones = {}
    for zone in reading.zones:
        if zone.id in zones:
            flags.append(f"duplicate_zone:{zone.id}")
            continue
        box = zone.box_2d
        if (
            len(box) != 4
            or not all(0 <= v <= 1000 for v in box)
            or box[0] >= box[2]
            or box[1] >= box[3]
        ):
            flags.append(f"bad_box:{zone.id}")
        zones[zone.id] = zone
    zone_order = {zone_id: index for index, zone_id in enumerate(zones)}

    blocks: dict[str, Block] = {}
    for block in reading.blocks:
        if block.id in blocks:
            flags.append(f"duplicate_block:{block.id}")
            continue
        if block.zone_id not in zones:
            flags.append(f"unknown_zone:{block.id}")
        blocks[block.id] = block
    for table in reading.tables:
        if table.zone_id not in zones:
            flags.append(f"unknown_zone:table {table.title or '(không tên)'}")

    parent_of: dict[str, str | None] = {}
    for block in blocks.values():
        parent = block.parent_id or None
        if parent is not None and parent not in blocks:
            flags.append(f"unknown_parent:{block.id}")
            parent = None
        parent_of[block.id] = parent
    for block_id in blocks:  # Cắt vòng: block nằm trong vòng thành gốc
        seen, current = set(), block_id
        while current is not None and current not in seen:
            seen.add(current)
            current = parent_of[current]
        if current == block_id:
            flags.append(f"parent_cycle:{block_id}")
            parent_of[block_id] = None

    position = {block_id: index for index, block_id in enumerate(blocks)}
    children: dict[str, list[Block]] = {}
    roots = []
    for block in blocks.values():
        parent = parent_of[block.id]
        if parent is None:
            roots.append(block)
        else:
            children.setdefault(parent, []).append(block)
    roots.sort(key=lambda b: (zone_order.get(b.zone_id, len(zone_order)), position[b.id]))

    coverage = outside = None
    source = words(text_layer)
    if len(source) >= MIN_WORDS:
        produced = set(words(reading_text(reading)))
        coverage = round(sum(word in produced for word in source) / len(source), 3)
        if coverage < MIN_COVERAGE:
            flags.append("text_omission")
    if len(layer_words) >= MIN_WORDS:
        boxes = [zone.box_2d for zone in zones.values() if len(zone.box_2d) == 4]
        missed = sum(
            not any(
                y0 - BOX_MARGIN <= y <= y1 + BOX_MARGIN and x0 - BOX_MARGIN <= x <= x1 + BOX_MARGIN
                for y0, x0, y1, x1 in boxes
            )
            for x, y in (((x0 + x1) / 2, (y0 + y1) / 2) for x0, y0, x1, y1, _ in layer_words)
        )
        outside = round(missed / len(layer_words), 3)
        if outside > MAX_OUTSIDE_RATIO:
            flags.append("zone_gap")
    return PageLayout(roots, children, flags, coverage, outside)


def _render(block: Block, layout: PageLayout, depth: int, lines: list[str]) -> None:
    text = " ".join(block.text.split())
    child_depth = 0
    if block.type == "heading":
        lines.append(f"\n{'#' * (min(max(block.level, 1), 3) + 1)} {text}\n")
    elif block.type in _LIST_TYPES:
        lines.append(f"{'  ' * depth}- {text}")
        child_depth = depth + 1
    elif block.type == "caption":
        lines.append(f"\n_{text}_\n")
    elif block.type == "footnote":
        lines.append(f"\n> {text}\n")
    else:
        lines.append(f"\n{text}\n")
    for child in layout.children.get(block.id, []):
        if child.type != "page_furniture":
            _render(child, layout, child_depth, lines)


def page_markdown(layout: PageLayout) -> tuple[list[str], bool]:
    """Dòng markdown của trang (bỏ page_furniture) và trang có heading không."""
    lines: list[str] = []
    for block in layout.roots:
        if block.type != "page_furniture":
            _render(block, layout, 0, lines)
    has_heading = any(
        block.type == "heading"
        for block in [*layout.roots, *(b for c in layout.children.values() for b in c)]
    )
    return lines, has_heading
