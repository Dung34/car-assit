"""Figure — hình trong tài liệu nguồn, chú giải đọc bằng code (docs/DATA.md mục 5)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Chunk chú thích hình: chỉ chữ nguồn đọc bằng code, không qua VLM
FIGURE_CAPTION_CHUNKER = "figure_caption"

# Hình lưu không mô tả: chỉ có ảnh, vị trí và chú giải đọc bằng code
NO_VLM = "none"

# Cờ trong `Figure.callout_issues`
HTML_LEGEND = "callouts_from_html_table"  # Sách HTML: chú giải là bảng ngay sau hình
BADGE_MISMATCH = "badge_order_mismatch"  # Ảnh số trong bảng không khớp thứ tự dòng: bỏ chú giải
STEP_CAPTION = "step_caption"  # Cả hình minh họa một bước "N. …", không có số trên hình
PAGE_LEGEND = "callouts_from_page_legend"  # Số nằm trong ảnh, chú giải lấy theo vị trí chữ

FigureStatus = Literal["draft", "approved", "rejected", "published"]  # SPEC mục 6


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Callout(_Frozen):
    """Nhãn trong hình ↔ chú giải: nội dung nguồn, ghép bằng code, không qua LLM."""

    label: str
    text: str


class CalloutPosition(_Frozen):
    label: str
    position_vi: str


class FigureDescription(_Frozen):
    """Phần do VLM sinh, không phải nguồn đã xác minh."""

    description_vi: str
    callout_positions: list[CalloutPosition] = Field(default_factory=list)
    text_in_image: str = ""


class Figure(_Frozen):
    # PDF: f"{doc_id}#fig-{pdf_page:03d}-{thứ tự:02d}"; HTML: f"{doc_id}#{section_id}-{thứ tự:02d}"
    figure_id: str
    doc_id: str
    pdf_page: int | None = Field(default=None, ge=1)  # Hình PDF
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)  # Point PDF
    section_id: str | None = None  # Hình sách HTML: mục chứa hình, khớp `Chunk.section_id`
    image_path: str  # Tương đối với DATA_DIR, ảnh gốc giữ nguyên
    image_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    callouts: list[Callout] = Field(default_factory=list)
    callout_issues: list[str] = Field(default_factory=list)
    description: FigureDescription
    status: FigureStatus = "draft"
    vlm_model: str
    prompt_version: str
    # Chunk `figure_caption` của hình; None: hình không có chữ nguồn,
    # không tìm được, agent không đưa ra
    chunk_id: str | None = None

    @model_validator(mode="after")
    def _one_place(self) -> Figure:
        if (self.pdf_page is None) == (self.section_id is None):
            raise ValueError("Figure cần đúng một trong pdf_page hoặc section_id")
        if self.pdf_page is not None and self.bbox is None:
            raise ValueError("Hình PDF cần bbox")
        return self


ICON_ID = re.compile(r"[\w-]{1,80}")
# Icon xen trong chữ: "[biểu tượng]" hoặc "[biểu tượng:<id>]" (sách HTML, ảnh ở inline_icon_path)
ICON_TOKEN = re.compile(r"\[biểu tượng(?::([\w-]{1,80}))?\]")


def inline_icon_path(doc_id: str, icon_id: str) -> str:
    """Ảnh icon xen trong chữ sách HTML (mã `[biểu tượng:icon_id]`), tương đối processed/."""
    return f"figures/{doc_id}/icons/{icon_id}.png"


class IconOccurrence(_Frozen):
    pdf_page: int = Field(ge=1)
    bbox: list[float] = Field(min_length=4, max_length=4)
    name_vi: str


class CalloutRef(_Frozen):
    figure_id: str
    label: str


class Icon(_Frozen):
    """Một biểu tượng, gộp các lần xuất hiện giống nhau. Tên và mô tả là nội dung nguồn."""

    icon_id: str  # f"{doc_id}#icon-{4 ký tự đầu của phash}"
    doc_id: str
    phash: str
    image_path: str  # Tương đối với DATA_DIR/processed
    name_vi: str
    description_vi: str
    occurrences: list[IconOccurrence] = Field(min_length=1)
    callout_refs: list[CalloutRef] = Field(default_factory=list)
