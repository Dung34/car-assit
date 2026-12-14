"""Document, Chunk, Provenance — hợp đồng dữ liệu v1 (xem docs/DATA.md)."""

from __future__ import annotations

import re
from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CONTRACT_VERSION = "2.3"

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
# `<doc_family>--<version_slug>` (docs/DATA.md); ID cũ không có `--` vẫn hợp lệ tới khi đổi tên
DOC_ID_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*(?:--[a-z0-9]+(?:-[a-z0-9]+)*)?$"
CHUNK_ID_PATTERN = r"^[a-z0-9-]+#[0-9a-f]{8}#\d{5}$"
SECTION_ID_PATTERN = r"^(?:\w+(?:-\w+)*(?:~[2-9][0-9]*|~1[0-9]+)?|~intro|~section-[1-9][0-9]*)$"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DocType(StrEnum):
    VEHICLE_PROFILE = "vehicle_profile"
    MANUAL = "manual"
    WARRANTY_POLICY = "warranty_policy"
    SALES_POLICY = "sales_policy"
    PRICE_LIST = "price_list"
    SPEC_SHEET = "spec_sheet"
    MAINTENANCE_SCHEDULE = "maintenance_schedule"
    FAQ = "faq"
    SERVICE_POLICY = "service_policy"
    FEE_REGULATION = "fee_regulation"  # Văn bản nhà nước về thuế, phí, lệ phí xe
    MAINTENANCE_TABLE = "maintenance_table"  # Bảng lịch bảo dưỡng đã trích thành rule
    FACT_TABLE = "fact_table"  # Bảng dữ kiện nhập trên trang admin (giá, màu, ưu đãi, thông số)


# Nguồn chỉ cấp dữ liệu bảng cho tool: có dòng documents, không chunk, không vào corpus tìm kiếm
TOOL_ONLY_DOC_TYPES = frozenset(
    {DocType.FEE_REGULATION, DocType.MAINTENANCE_TABLE, DocType.FACT_TABLE}
)


class SourceFormat(StrEnum):
    PDF = "pdf"
    MARKDOWN = "markdown"
    HTML = "html"
    CSV = "csv"
    PNG = "png"
    JPEG = "jpeg"


class Language(StrEnum):
    VI = "vi"
    EN = "en"


class VehicleGroup(StrEnum):
    CUV = "CUV"
    SEDAN = "SEDAN"
    SUV = "SUV"
    MINICAR = "MINICAR"
    E_BUS = "E-BUS"
    MPV = "MPV"
    VAN = "VAN"
    PICKUP = "PICKUP"


class Document(_Frozen):
    """Metadata tài liệu đã sẵn sàng, dùng chung cho collector, ingestion và storage."""

    doc_id: str = Field(pattern=DOC_ID_PATTERN, max_length=120)
    title: str
    source_uri: str  # URL công khai, hoặc "upload://<filename>"
    format: SourceFormat
    doc_type: DocType
    brand: str = "VinFast"
    model: str | None = None  # vd. "VF 8"; None nếu tài liệu chung cho mọi mẫu
    model_year: int | None = Field(default=None, ge=2018, le=2100)
    vehicle_group: VehicleGroup | None = None
    trim: str | None = None
    market: str = "VN"
    language: Language = Language.VI
    effective_date: date | None = None  # Không lấy ngày crawl điền vào đây
    version: str | None = None
    checksum_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    retrieved_at: datetime
    license_note: str = ""


class TextBlock(_Frozen):
    """Các đoạn cùng đề mục hoặc một nhóm của bảng; `header` là ngữ cảnh, lặp lại ở mỗi chunk."""

    header: str
    rows: list[str]


class PageText(_Frozen):
    """A physical PDF page, or a Markdown region with one full heading path."""

    page: int | None = Field(default=None, ge=1)
    page_label: str | None = None  # Số in trên trang, nếu khác số vật lý
    section_path: list[str] = Field(default_factory=list)
    section_id: str | None = Field(default=None, pattern=SECTION_ID_PATTERN)
    warnings: list[str] = Field(default_factory=list)
    text: str
    blocks: list[TextBlock] = Field(default_factory=list)  # Nội dung theo cấu trúc, nếu parser có


class ParsedDocument(_Frozen):
    """Đầu ra của Parser. Text đã chuẩn hóa Unicode NFC."""

    document: Document
    processing_revision: str | None = None
    pages: list[PageText] = Field(min_length=1)


class Chunk(_Frozen):
    """Đơn vị được index và trả về khi retrieval."""

    chunk_id: str = Field(pattern=CHUNK_ID_PATTERN)  # f"{doc_id}#{set_key}#{seq:05d}"
    doc_id: str = Field(pattern=DOC_ID_PATTERN)
    seq: int = Field(ge=0)
    text: str = Field(min_length=1)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    section_path: list[str] = Field(default_factory=list)
    section_id: str | None = Field(default=None, pattern=SECTION_ID_PATTERN)
    chunker: str  # vd. "fixed"
    chunk_config_hash: str = Field(pattern=r"^[0-9a-f]{8}$")
    # Bộ chunk (DATA.md §5): bộ đầu tiên = chunk_config_hash; output khác cho cùng config sinh
    # bộ mới, set_key lấy từ nội dung. Không truyền thì mặc định = chunk_config_hash.
    set_key: str = Field(default="", pattern=r"^[0-9a-f]{8}$")
    # Metadata lặp lại từ Document để filter mà không cần join
    doc_type: DocType
    model: str | None = None
    model_year: int | None = None
    language: Language = Language.VI

    @model_validator(mode="before")
    @classmethod
    def _default_set(cls, data):
        if isinstance(data, dict) and not data.get("set_key"):
            return data | {"set_key": data.get("chunk_config_hash")}
        return data

    @model_validator(mode="after")
    def _check_location(self) -> Chunk:
        if self.page_start is None and not self.section_path:
            raise ValueError("chunk cần page_start hoặc section_path để citation")
        if (self.page_start is None) != (self.page_end is None):
            raise ValueError("page_start và page_end phải cùng có hoặc cùng None")
        if self.page_start is not None and self.page_end < self.page_start:
            raise ValueError("page_end < page_start")
        expected = f"{self.doc_id}#{self.set_key}#{self.seq:05d}"
        if self.chunk_id != expected:
            raise ValueError(f"chunk_id phải là {expected!r}")
        return self

    def evidence_units(self) -> set[str]:
        """Đơn vị bằng chứng ổn định mà chunk bao phủ (dùng để chấm Recall/MRR)."""
        if self.page_start is not None:
            return {
                evidence_unit(self.doc_id, page=p)
                for p in range(self.page_start, self.page_end + 1)
            }
        return {
            evidence_unit(self.doc_id, section=self.section_path[0], section_id=self.section_id)
        }


def evidence_unit(
    doc_id: str,
    *,
    page: int | None = None,
    section: str | None = None,
    section_id: str | None = None,
) -> str:
    """Evidence key: doc_id@p12 for PDF, doc_id@s<section_id> for Markdown."""
    if page is not None:
        return f"{doc_id}@p{page}"
    if section_id is not None:
        if not re.fullmatch(SECTION_ID_PATTERN, section_id):
            raise ValueError("Invalid section_id")
        return f"{doc_id}@s{section_id}"
    if section:
        return f"{doc_id}@s{section_slug(section)}"
    raise ValueError("evidence_unit cần page hoặc section")


def section_slug(text: str) -> str:
    return re.sub(r"[^\w]+", "-", text.strip().lower()).strip("-")


WriteStatus = Literal["stored", "duplicate", "rechunked", "metadata_updated"]


class DocumentWriteResult(_Frozen):
    """Result of committing one complete chunk set and optional metadata changes.

    `metadata_updated` stays separate: a rechunk can also apply metadata corrections.
    """

    document: Document
    chunks: list[Chunk]
    status: WriteStatus
    metadata_updated: bool = False


RetrievalMethod = Literal["bm25", "dense", "hybrid_rrf"]


class SearchFilter(_Frozen):
    """Filter metadata; xử lý ở `src/retrieval/filters.py`."""

    doc_ids: list[str] | None = None
    doc_type: list[DocType] | None = None
    model: str | None = None
    model_year: int | None = None
    language: Language | None = None
    vehicle_group: VehicleGroup | None = None
    # Ngày cần tra để chọn bản hiện hành của mỗi family (docs/DATA.md); None = hôm nay
    as_of: date | None = None
    # True: giữ mọi bản đã có hiệu lực tại as_of (cả bản đã bị thay), để so sánh với bản cũ
    all_versions: bool = False


class RetrievedChunk(_Frozen):
    """Một kết quả retrieval. rank 1-based; score càng cao càng liên quan."""

    chunk: Chunk
    rank: int = Field(ge=1)
    score: float
    method: RetrievalMethod
