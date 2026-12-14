"""Phân tích hình học một trang PDF: nét vẽ, ảnh, bảng, hộp cảnh báo (docs/DATA.md mục 5).

`find_tables` bỏ sót bảng một hàng, nên có thêm bảng dựng từ khung nét kẻ. Khung mà đa số hàng
chỉ có một ô là hộp cảnh báo, không phải bảng. Cả hai đều nằm ngoài vùng hình.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import pymupdf

TABLE_PAD_PT = 3  # Viền bảng nằm lệch ra ngoài bbox của find_tables
THIN_PT = 2  # Nét kẻ bảng: một chiều không quá 2pt
SNAP_PT = 2  # Gộp các tọa độ đường kẻ gần nhau
BUCKET_PT = 50  # Ô lưới không gian khi gom nét kẻ thành khung bảng
LEGEND = re.compile(r"^([A-Z]|\d{1,2})\.\s+(.+)$")
LABEL = re.compile(r"^([A-Z]|\d{1,2})$")  # Nhãn đơn lẻ trong hình: `A`, `12`


def grow(rect: pymupdf.Rect, distance: float) -> pymupdf.Rect:
    return rect + (-distance, -distance, distance, distance)


def clip(rect: pymupdf.Rect, area: pymupdf.Rect) -> pymupdf.Rect | None:
    """Giao hai rect, giữ rect suy biến (đường kẻ có một chiều bằng 0)."""
    x0, y0 = max(rect.x0, area.x0), max(rect.y0, area.y0)
    x1, y1 = min(rect.x1, area.x1), min(rect.y1, area.y1)
    return pymupdf.Rect(x0, y0, x1, y1) if x0 <= x1 and y0 <= y1 else None


def center(rect: pymupdf.Rect) -> pymupdf.Point:
    return pymupdf.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)


def in_any(rect: pymupdf.Rect, areas: list[pymupdf.Rect], pad: float = 0) -> bool:
    return any(grow(area, pad).contains(rect) for area in areas)


@dataclass(frozen=True)
class Table:
    bbox: pymupdf.Rect
    rows: list[list[pymupdf.Rect | None]]
    has_icon: list[list[bool]]


@dataclass(frozen=True)
class PageLayout:
    rect: pymupdf.Rect
    words: list[tuple]  # Nguyên dạng get_text("words")
    drawings: list[dict]  # Đã cắt theo clip, có khóa `curves`
    images: list[pymupdf.Rect]
    tables: list[Table]
    boxes: list[pymupdf.Rect]  # Hộp cảnh báo


def _curves(drawing: dict) -> int:
    """Số nét cong hoặc xiên: hình minh họa có, khung bảng và hộp chữ thì không."""
    count = 0
    for item in drawing["items"]:
        is_slanted = (
            item[0] == "l" and abs(item[1].x - item[2].x) > 0.5 and abs(item[1].y - item[2].y) > 0.5
        )
        count += item[0] in ("c", "qu") or is_slanted
    return count


def _visible_drawings(page: pymupdf.Page) -> list[dict]:
    """Path với rect đã cắt theo clip: nét ẩn tràn ngoài clip làm hình phình ra hình bên cạnh."""
    drawings: list[dict] = []
    clips: list[tuple[int, pymupdf.Rect]] = []
    for drawing in page.get_drawings(extended=True):
        while clips and clips[-1][0] >= drawing["level"]:
            clips.pop()
        if drawing["type"] == "clip":
            clips.append((drawing["level"], pymupdf.Rect(drawing["scissor"])))
        elif drawing["type"] in ("f", "s", "fs"):
            rect = clip(drawing["rect"], clips[-1][1]) if clips else drawing["rect"]
            if rect is not None:
                drawings.append({**drawing, "rect": rect, "curves": _curves(drawing)})
    return drawings


def _snap(values: list[float]) -> list[float]:
    groups: list[list[float]] = []
    for value in sorted(values):
        if groups and value - groups[-1][-1] <= SNAP_PT:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [sum(group) / len(group) for group in groups]


def _thin_segments(drawings: list[dict]) -> tuple[list[pymupdf.Rect], list[pymupdf.Rect]]:
    """Nét kẻ ngang và dọc từ các path chỉ gồm đoạn thẳng trục và hình chữ nhật."""
    horizontal, vertical = [], []
    for drawing in drawings:
        if drawing["curves"]:
            continue
        for item in drawing["items"]:
            if item[0] == "re":
                rect = pymupdf.Rect(item[1])
            elif item[0] == "l":
                rect = pymupdf.Rect(item[1], item[2]).normalize()
            else:
                continue
            if rect.height <= THIN_PT < rect.width:
                horizontal.append(rect)
            elif rect.width <= THIN_PT < rect.height:
                vertical.append(rect)
    return horizontal, vertical


def _components(rects: list[pymupdf.Rect]) -> list[list[int]]:
    """Gom các nét chạm nhau bằng union-find, chia lưới không gian để khỏi so mọi cặp."""
    parent = list(range(len(rects)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    grown = [grow(rect, 1.5) for rect in rects]
    buckets: dict[tuple[int, int], list[int]] = {}
    for i, rect in enumerate(grown):
        for bx in range(int(rect.x0 // BUCKET_PT), int(rect.x1 // BUCKET_PT) + 1):
            for by in range(int(rect.y0 // BUCKET_PT), int(rect.y1 // BUCKET_PT) + 1):
                buckets.setdefault((bx, by), []).append(i)
    for members in buckets.values():
        for a, i in enumerate(members):
            for j in members[a + 1 :]:
                if grown[i].intersects(grown[j]):
                    parent[find(i)] = find(j)

    components: dict[int, list[int]] = {}
    for i in range(len(rects)):
        components.setdefault(find(i), []).append(i)
    return list(components.values())


def _grid_tables(
    drawings: list[dict], skip: list[pymupdf.Rect], words: list[tuple]
) -> list[tuple[pymupdf.Rect, list[list[pymupdf.Rect]]]]:
    """Dựng lưới ô từ khung nét kẻ: trả (bbox, các hàng ô)."""
    horizontal, vertical = _thin_segments(drawings)
    horizontal = [r for r in horizontal if not any(s.contains(r) for s in skip)]
    vertical = [r for r in vertical if not any(s.contains(r) for s in skip)]
    segments = horizontal + vertical
    grids = []
    for component in _components(segments):
        h = [segments[i] for i in component if i < len(horizontal)]
        v = [segments[i] for i in component if i >= len(horizontal)]
        ys = _snap([(r.y0 + r.y1) / 2 for r in h])
        xs = _snap([(r.x0 + r.x1) / 2 for r in v])
        if len(xs) < 2 or len(ys) < 2:
            continue
        rows = []
        for y0, y1 in zip(ys, ys[1:], strict=False):
            if y1 - y0 < 4:
                continue
            middle = (y0 + y1) / 2
            crossing = [
                x
                for x in xs
                if any(
                    abs((r.x0 + r.x1) / 2 - x) <= SNAP_PT and r.y0 - 1 <= middle <= r.y1 + 1
                    for r in v
                )
            ]
            cells = [
                pymupdf.Rect(a, y0, b, y1) for a, b in zip(crossing, crossing[1:], strict=False)
            ]
            if cells:
                rows.append(cells)
        cells = [cell for row in rows for cell in row]
        if len(cells) < 2:
            continue
        with_text = sum(
            1 for cell in cells if any(cell.contains(center(pymupdf.Rect(w[:4]))) for w in words)
        )
        if with_text * 3 < len(cells):
            continue
        bbox = pymupdf.Rect(cells[0])
        for cell in cells:
            bbox |= cell
        grids.append((bbox, rows))
    return grids


def _overlap_ratio(a: pymupdf.Rect, b: pymupdf.Rect) -> float:
    """Diện tích giao trên diện tích hình nhỏ hơn."""
    intersection = pymupdf.Rect(a) & b
    if intersection.is_empty:
        return 0.0
    return intersection.get_area() / max(min(a.get_area(), b.get_area()), 1e-6)


def _has_icon(cell: pymupdf.Rect | None, images: list[pymupdf.Rect], drawings: list[dict]) -> bool:
    if cell is None:
        return False
    if any(cell.contains(center(image)) for image in images):
        return True
    return any(d["curves"] and cell.contains(d["rect"]) for d in drawings)


def analyze_page(page: pymupdf.Page) -> PageLayout:
    words = page.get_text("words")
    drawings = _visible_drawings(page)
    images = [pymupdf.Rect(info["bbox"]) for info in page.get_image_info()]

    grids: list[tuple[pymupdf.Rect, list[list[pymupdf.Rect | None]]]] = [
        (
            pymupdf.Rect(found.bbox),
            [[pymupdf.Rect(c) if c else None for c in row.cells] for row in found.rows],
        )
        for found in page.find_tables().tables
    ]
    skip = [grow(bbox, TABLE_PAD_PT) for bbox, _ in grids]
    boxes = []
    for bbox, rows in _grid_tables(drawings, skip, words):
        single = [row[0] for row in rows if len(row) == 1]
        if len(single) * 2 > len(rows):
            # Hộp cảnh báo có thể dính vài nét của hình bên cạnh nên chỉ lấy các hàng một ô
            box = pymupdf.Rect(single[0])
            for cell in single:
                box |= cell
            boxes.append(box)
        elif not any(_overlap_ratio(bbox, s) > 0.5 for s in skip):
            grids.append((bbox, rows))
    grids.sort(key=lambda grid: (grid[0].y0, grid[0].x0))
    tables = [
        Table(bbox, rows, [[_has_icon(cell, images, drawings) for cell in row] for row in rows])
        for bbox, rows in grids
    ]
    return PageLayout(page.rect, words, drawings, images, tables, boxes)


def cell_text(words: list[tuple], cell: pymupdf.Rect | None) -> str:
    """Chữ trong ô theo dòng, từ `words` vì find_tables().extract() làm mất dấu cách."""
    if cell is None:
        return ""
    lines: dict[tuple[int, int], list[str]] = {}
    for word in words:
        if cell.contains(center(pymupdf.Rect(word[:4]))):
            lines.setdefault((word[5], word[6]), []).append(word[4])
    joined = " ".join(" ".join(line) for line in lines.values())
    return unicodedata.normalize("NFC", joined)
