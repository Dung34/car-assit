"""Từ điển icon: cắt icon trong ô bảng, khử trùng bằng perceptual hash (docs/DATA.md mục 5).

Tên và mô tả lấy từ các ô cùng hàng nên là nội dung nguồn, không qua VLM. Icon không có tên bị
bỏ: trên Theon đó là chi tiết của hình trong bảng tem nhãn trang 73, không phải biểu tượng.
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import imagehash
import pymupdf
from PIL import Image

from src.domain.documents import Document
from src.domain.figures import CalloutRef, Figure, Icon, IconOccurrence
from src.ingestion.pdf_layout import LEGEND, PageLayout, Table, cell_text, center, clip, grow

ICON_PAD_PT = 2
PHASH_MAX_DISTANCE = 6  # Khoảng cách Hamming tối đa để coi hai icon là một
INDICATOR = re.compile(r"^(đèn chỉ thị|chỉ thị|biểu tượng|chế độ)", re.IGNORECASE)
# Không có "trái", "phải": hai icon xi-nhan chỉ khác nhau ở hai từ này
STOPWORDS = {
    "đèn",
    "chỉ",
    "thị",
    "bật",
    "tắt",
    "công",
    "tắc",
    "chế",
    "độ",
    "lái",
    "trên",
    "hmi",
    "của",
    "các",
    "khi",
    "xe",
    "và",
    "hiển",
    "biểu",
    "tượng",
    "nút",
    "được",
    "sẽ",
}


@dataclass(frozen=True)
class IconInstance:
    """Một lần xuất hiện của icon, trước khi khử trùng."""

    pdf_page: int
    bbox: list[float]
    name_vi: str
    description_vi: str
    png: bytes


def _icon_bbox(layout: PageLayout, cell: pymupdf.Rect) -> pymupdf.Rect | None:
    parts = [image for image in layout.images if cell.contains(center(image))]
    if not parts:
        parts = [d["rect"] for d in layout.drawings if d["curves"] and cell.contains(d["rect"])]
    if not parts:
        return None
    box = pymupdf.Rect(parts[0])
    for part in parts[1:]:
        box |= part
    return box


def _heading_above(layout: PageLayout, table: Table) -> str | None:
    """Dòng `X. ...` ngay trên bảng: tên icon của bảng hai cột như "Công tắc còi"."""
    lines: dict[tuple[int, int], list[tuple]] = {}
    for word in layout.words:
        if word[3] <= table.bbox.y0 + 1:
            lines.setdefault((word[5], word[6]), []).append(word)
    if not lines:
        return None
    last = max(lines.values(), key=lambda line: line[0][3])
    text = unicodedata.normalize("NFC", " ".join(word[4] for word in last))
    match = LEGEND.match(text)
    return match[2].strip() if match else None


def _row_name(
    layout: PageLayout, table: Table, row_index: int, icon_column: int
) -> tuple[str | None, str]:
    """Bảng ba cột: ô kế icon là tên, ô sau là mô tả. Bảng hai cột: tên lấy từ dòng trên bảng."""
    row = table.rows[row_index]
    texts = [
        text
        for i, cell in enumerate(row)
        if i != icon_column and (text := cell_text(layout.words, cell))
    ]
    if len(texts) >= 2:
        own = cell_text(layout.words, row[icon_column])
        return f"{own} {texts[0]}".strip(), " ".join(texts[1:])
    return _heading_above(layout, table), texts[0] if texts else ""


def find_icon_instances(
    page: pymupdf.Page, layout: PageLayout, render_dpi: int
) -> list[IconInstance]:
    instances = []
    for table in layout.tables:
        for row_index, row in enumerate(table.rows):
            for column, cell in enumerate(row):
                if not table.has_icon[row_index][column]:
                    continue
                bbox = _icon_bbox(layout, cell)
                if bbox is None:
                    continue
                name, description = _row_name(layout, table, row_index, column)
                if not name:
                    continue
                area = clip(grow(bbox, ICON_PAD_PT), page.rect)
                png = page.get_pixmap(dpi=render_dpi, clip=area).tobytes("png")
                instances.append(
                    IconInstance(
                        pdf_page=page.number + 1,
                        bbox=[round(value, 2) for value in bbox],
                        name_vi=name,
                        description_vi=description,
                        png=png,
                    )
                )
    return instances


def build_icon_dictionary(
    instances: list[IconInstance], document: Document, output_dir: Path
) -> list[Icon]:
    """Khử trùng theo perceptual hash, ghi PNG mỗi icon một lần vào `figures/<doc_id>/`."""
    groups: list[tuple[imagehash.ImageHash, IconInstance, list[IconOccurrence]]] = []
    for instance in instances:
        phash = imagehash.phash(Image.open(io.BytesIO(instance.png)))
        occurrence = IconOccurrence(
            pdf_page=instance.pdf_page, bbox=instance.bbox, name_vi=instance.name_vi
        )
        same = next((group for group in groups if group[0] - phash <= PHASH_MAX_DISTANCE), None)
        if same:
            same[2].append(occurrence)
        else:
            groups.append((phash, instance, [occurrence]))

    icons: list[Icon] = []
    used: set[str] = set()
    for phash, instance, occurrences in groups:
        name = f"icon-{str(phash)[:4]}"
        while name in used:
            name += "x"
        used.add(name)
        relative = f"figures/{document.doc_id}/{name}.png"
        target = output_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(instance.png)
        icons.append(
            Icon(
                icon_id=f"{document.doc_id}#{name}",
                doc_id=document.doc_id,
                phash=str(phash),
                image_path=relative,
                name_vi=instance.name_vi,
                description_vi=instance.description_vi,
                occurrences=occurrences,
            )
        )
    return icons


def _distinct_words(text: str) -> set[str]:
    words = re.findall(r"\w+", text.casefold())
    return {word for word in words if len(word) >= 2 and word not in STOPWORDS}


def link_icons_to_callouts(icons: list[Icon], figures: list[Figure]) -> list[Icon]:
    """Nối icon với nhãn chỉ thị theo tên: icon trong sơ đồ vector HMI không cắt riêng được."""
    linked = []
    for icon in icons:
        name = _distinct_words(icon.name_vi)
        refs = [
            CalloutRef(figure_id=figure.figure_id, label=callout.label)
            for figure in figures
            for callout in figure.callouts
            if (words := _distinct_words(callout.text))
            and INDICATOR.match(callout.text)
            and words <= name
        ]
        linked.append(icon.model_copy(update={"callout_refs": refs}))
    return linked
