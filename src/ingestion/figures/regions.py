"""Tìm vùng hình trong thân trang PDF: hình vector và ảnh bitmap (docs/DATA.md mục 5)."""

from __future__ import annotations

from itertools import combinations

import pymupdf

from src.core.config import FigureConfig
from src.ingestion.pdf_layout import TABLE_PAD_PT, PageLayout, center, clip, grow, in_any

MERGE_GAP_PT = 5  # Sơ đồ vector hay bị tách thành nhiều cụm sát nhau
FULL_WIDTH_RATIO = 0.8  # Nét thẳng gần hết bề ngang là đường kẻ trang, không phải hình


def _merge(rects: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
    merged = list(rects)
    while True:
        for i, j in combinations(range(len(merged)), 2):
            if grow(merged[i], MERGE_GAP_PT).intersects(merged[j]):
                merged[i] = merged[i] | merged.pop(j)
                break
        else:
            return merged


def find_regions(
    page: pymupdf.Page, layout: PageLayout, config: FigureConfig
) -> list[pymupdf.Rect]:
    """Vùng hình trong thân trang, gồm hình vector và ảnh bitmap, theo thứ tự đọc.

    Bảng và hộp cảnh báo nằm ngoài vùng hình: thiếu bước này, hộp cảnh báo dính vào hình bên cạnh
    (trang 54 của Theon) và tem nhãn trong bảng gộp thành một hình (trang 73).
    """
    body = pymupdf.Rect(
        layout.rect.x0,
        layout.rect.y0 + config.margin_top_pt,
        layout.rect.x1,
        layout.rect.y1 - config.margin_bottom_pt,
    )
    excluded = [table.bbox for table in layout.tables] + layout.boxes
    drawings = []
    for drawing in layout.drawings:
        rect = clip(drawing["rect"], body)
        if rect is None or (rect.width < 0.1 and rect.height < 0.1):
            continue
        is_rule = not drawing["curves"] and rect.width >= FULL_WIDTH_RATIO * body.width
        if not is_rule and not in_any(rect, excluded, TABLE_PAD_PT):
            drawings.append({**drawing, "rect": rect})

    regions = []
    curved = [d for d in drawings if d["curves"]]
    if curved:  # Cụm chỉ có nét thẳng bị bỏ, không cần gom cụm cho trang chỉ có khung
        for cluster in page.cluster_drawings(drawings=drawings):
            grown = grow(cluster, 0.5)
            if any(grown.contains(d["rect"]) for d in curved):
                regions.append(pymupdf.Rect(cluster))
    for image in layout.images:
        if center(image) in body and not in_any(image, excluded, TABLE_PAD_PT):
            regions.append(image & body)

    kept = [
        rect
        for rect in _merge(regions)
        if rect.width >= config.min_size_pt and rect.height >= config.min_size_pt
    ]
    return sorted(kept, key=lambda rect: (rect.y0, rect.x0))
