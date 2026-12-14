"""Mở PDF brochure, đánh giá lớp chữ từng trang và render ảnh trang cho VLM.

Lớp chữ chỉ dùng để kiểm chứng số VLM đọc. PDF tiếng Việt hay có font map sai
(TCVN3/VNI, vùng Private Use): còn chữ nhưng là rác, nên phải chấm chất lượng trước khi tin.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from src.core.files import checksum_file

MAX_PAGES = 200
MAX_BYTES = 100 * 1024 * 1024
MIN_TEXT_CHARS = 20  # Ít hơn: coi như trang không có lớp chữ (chỉ số trang, logo)
MIN_TEXT_QUALITY = 0.97
RENDER_MAX_SIDE = 3072  # Cạnh dài tối đa (px) của ảnh gửi VLM


def _vietnamese_letters() -> frozenset[str]:
    vowels = "aăâeêioôơuưy"
    tones = ("", "̀", "́", "̉", "̃", "̣")
    letters = {unicodedata.normalize("NFC", v + t) for v in vowels for t in tones}
    letters |= set("đ")
    return frozenset(letters | {letter.upper() for letter in letters})


_LETTERS = _vietnamese_letters()
# Ký hiệu hợp lệ thường gặp trong brochure; ngoài tập này (µ, ¸, ®­ kiểu TCVN3, PUA, U+FFFD) là rác.
_SYMBOLS = frozenset("–—…“”‘’•·×±°²³€₫©®™≤≥→")


class BrochureError(ValueError):
    """PDF không đọc được hoặc vượt giới hạn; thông báo an toàn để trả cho người dùng."""


Word = tuple[float, float, float, float, str]  # (x0, y0, x1, y1, từ)


@dataclass(frozen=True)
class PageInfo:
    number: int  # Bắt đầu từ 1, như số trang PDF
    width_pt: float
    height_pt: float
    text: str
    text_quality: float  # Tỉ lệ ký tự hợp lệ trên ký tự khác khoảng trắng; 0 khi không có chữ
    words: list[Word]  # Từ của lớp chữ, toạ độ thang 0–1000 như box_2d của VLM

    @property
    def has_text_layer(self) -> bool:
        """Lớp chữ đủ dài và sạch để làm bằng chứng đối chiếu."""
        chars = sum(not char.isspace() for char in self.text)
        return chars >= MIN_TEXT_CHARS and self.text_quality >= MIN_TEXT_QUALITY


@dataclass(frozen=True)
class BrochurePdf:
    path: Path
    sha256: str
    pages: list[PageInfo]


def text_quality(text: str) -> float:
    chars = [char for char in unicodedata.normalize("NFC", text) if not char.isspace()]
    if not chars:
        return 0.0
    valid = sum(
        (char.isascii() and char.isprintable()) or char in _LETTERS or char in _SYMBOLS
        for char in chars
    )
    return valid / len(chars)


def inspect_pdf(path: Path) -> BrochurePdf:
    if not path.is_file():
        raise BrochureError(f"không tìm thấy file {path.name}")
    if path.stat().st_size > MAX_BYTES:
        raise BrochureError(f"{path.name} lớn hơn {MAX_BYTES // (1024 * 1024)} MB")
    try:
        document = pymupdf.open(path)
    except (pymupdf.FileDataError, RuntimeError) as exc:
        raise BrochureError(f"{path.name} không phải PDF đọc được") from exc
    with document:
        if not document.is_pdf:
            raise BrochureError(f"{path.name} không phải PDF")
        if document.needs_pass:
            raise BrochureError(f"{path.name} có mật khẩu")
        if not 0 < document.page_count <= MAX_PAGES:
            raise BrochureError(f"{path.name} có {document.page_count} trang, cần 1–{MAX_PAGES}")
        pages = []
        for page in document:
            text = page.get_text("text", sort=True)
            width, height = page.rect.width, page.rect.height
            words = [
                (x0 / width * 1000, y0 / height * 1000, x1 / width * 1000, y1 / height * 1000, w)
                for x0, y0, x1, y1, w, *_ in page.get_text("words")
            ]
            pages.append(
                PageInfo(
                    number=page.number + 1,
                    width_pt=width,
                    height_pt=height,
                    text=text,
                    text_quality=text_quality(text),
                    words=words,
                )
            )
    return BrochurePdf(path=path, sha256=checksum_file(path), pages=pages)


def box_rect(box: list[int], width: float, height: float) -> pymupdf.Rect:
    """box_2d [ymin, xmin, ymax, xmax] thang 0–1000 → Rect theo pt của trang."""
    y0, x0, y1, x1 = box
    return pymupdf.Rect(
        x0 * width / 1000, y0 * height / 1000, x1 * width / 1000, y1 * height / 1000
    )


def render_page(
    path: Path, number: int, *, max_side: int = RENDER_MAX_SIDE, box: list[int] | None = None
) -> bytes:
    """PNG của trang, hoặc vùng `box` (box_2d) phóng to; cạnh dài đúng `max_side` px."""
    with pymupdf.open(path) as document:
        page = document[number - 1]
        clip = box_rect(box, page.rect.width, page.rect.height) if box else page.rect
        scale = max_side / max(clip.width, clip.height)
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
        return pixmap.tobytes("png")


def render_zones(
    path: Path, number: int, zones: list[tuple[str, list[int]]], out: Path, *, max_side: int = 1400
) -> None:
    """Ảnh JPEG của trang có khung từng vùng (box_2d thang 0–1000) và nhãn thứ tự đọc."""
    colors = [
        (0.85, 0.1, 0.1),
        (0.1, 0.45, 0.85),
        (0.1, 0.6, 0.2),
        (0.8, 0.45, 0),
        (0.55, 0.2, 0.7),
    ]
    with pymupdf.open(path) as document:  # Chỉ vẽ trong bộ nhớ, không lưu PDF
        page = document[number - 1]
        width, height = page.rect.width, page.rect.height
        for index, (label, box) in enumerate(zones):
            if len(box) != 4:
                continue
            rect = box_rect(box, width, height)
            color = colors[index % len(colors)]
            page.draw_rect(rect, color=color, width=2)
            page.insert_text(rect.tl + (3, 11), f"{index + 1}. {label}", fontsize=10, color=color)
        scale = max_side / max(width, height)
        page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).save(out, jpg_quality=75)
