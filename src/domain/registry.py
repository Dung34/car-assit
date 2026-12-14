"""Danh mục xe và tài liệu theo phiên bản (docs/DATA.md).

`Registry` là ranh giới validate khi nạp danh mục vào DB (bootstrap, admin API sau này):
mọi tham chiếu giữa xe, family và phiên bản được kiểm tra một lần ở đây.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.domain.documents import (
    SLUG_PATTERN,
    DocType,
    Language,
    SourceFormat,
    VehicleGroup,
)

VERSION_SEPARATOR = "--"
VERSIONED_DOC_ID_PATTERN = (
    r"^[a-z0-9]+(?:-[a-z0-9]+)*" + VERSION_SEPARATOR + r"[a-z0-9]+(?:-[a-z0-9]+)*$"
)
DocumentStatus = Literal["draft", "approved", "retired", "rejected"]
SourceTier = Literal["official", "dealer", "synthetic", "generated"]
FamilyScope = Literal["vehicle", "shared", "regulation"]


def family_of(doc_id: str) -> str:
    """Family của một phiên bản: phần trước VERSION_SEPARATOR trong doc_id."""
    return doc_id.split(VERSION_SEPARATOR, 1)[0]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class VehicleModel(_Frozen):
    model_key: str = Field(pattern=SLUG_PATTERN)
    name: str = Field(min_length=1)
    brand: str = Field(default="VinFast", min_length=1)
    group: VehicleGroup
    aliases: list[str] = Field(default_factory=list)
    status: Literal["on_sale", "discontinued"] = "on_sale"
    model_years: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_years(self) -> VehicleModel:
        if any(not 2018 <= year <= 2100 for year in self.model_years):
            raise ValueError(f"{self.model_key}: model_year ngoài khoảng 2018–2100")
        if len(set(self.model_years)) != len(self.model_years):
            raise ValueError(f"{self.model_key}: model_year lặp")
        return self


class Family(_Frozen):
    doc_family: str = Field(pattern=SLUG_PATTERN)
    doc_type: DocType
    title: str = Field(min_length=1)
    language: Language = Language.VI
    publisher: str = "VinFast"
    source_tier: SourceTier = "official"
    scope: FamilyScope


class Applicability(_Frozen):
    """Phiên bản áp dụng cho xe nào; năm null nghĩa là mở, trims null nghĩa là mọi trim."""

    model: str = Field(pattern=SLUG_PATTERN)
    from_year: int | None = Field(default=None, ge=2018, le=2100)
    to_year: int | None = Field(default=None, ge=2018, le=2100)
    trims: list[str] | None = None

    @model_validator(mode="after")
    def _check_range(self) -> Applicability:
        if self.from_year and self.to_year and self.from_year > self.to_year:
            raise ValueError(f"{self.model}: from_year > to_year")
        return self


class DocumentVersion(_Frozen):
    doc_id: str = Field(pattern=VERSIONED_DOC_ID_PATTERN, max_length=120)
    legacy_ids: list[str] = Field(default_factory=list)
    status: DocumentStatus = "draft"
    version_label: str | None = None  # Nhãn đúng như nguồn in, chỉ để hiển thị
    title: str = Field(min_length=1)
    source_uri: str
    format: SourceFormat
    checksum_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    retrieved_at: datetime
    effective_date: date | None = None  # Chỉ ngày nguồn ghi; không dùng ngày crawl
    effective_date_note: str | None = None  # Bằng chứng, hoặc ghi rõ nguồn không ghi
    published_date: date | None = None
    market: str = "VN"
    license_note: str = ""
    applies_to: list[Applicability] = Field(default_factory=list)

    @property
    def doc_family(self) -> str:
        return family_of(self.doc_id)


class Registry(_Frozen):
    vehicles: list[VehicleModel] = Field(default_factory=list)
    families: list[Family] = Field(default_factory=list)
    documents: list[DocumentVersion] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_references(self) -> Registry:
        _unique("model_key", [v.model_key for v in self.vehicles])
        _unique("tên xe", [v.name for v in self.vehicles])
        _unique("doc_family", [f.doc_family for f in self.families])
        _unique("doc_id", [d.doc_id for d in self.documents])
        _unique("checksum_sha256", [d.checksum_sha256 for d in self.documents])
        _unique("doc_id cũ", [old for d in self.documents for old in d.legacy_ids])
        current = {d.doc_id for d in self.documents}
        if clash := current & {old for d in self.documents for old in d.legacy_ids}:
            raise ValueError(f"doc_id cũ trùng doc_id hiện hành: {sorted(clash)}")
        models = {v.model_key for v in self.vehicles}
        scopes = {f.doc_family: f.scope for f in self.families}
        for doc in self.documents:
            scope = scopes.get(doc.doc_family)
            if scope is None:
                raise ValueError(f"{doc.doc_id}: chưa khai báo family {doc.doc_family}")
            _unique(f"{doc.doc_id}: xe áp dụng", [a.model for a in doc.applies_to])
            if unknown := {a.model for a in doc.applies_to} - models:
                raise ValueError(f"{doc.doc_id}: model_key chưa khai báo {sorted(unknown)}")
            if scope == "vehicle" and not doc.applies_to:
                raise ValueError(f"{doc.doc_id}: family scope vehicle cần applies_to")
            if scope != "vehicle" and doc.applies_to:
                raise ValueError(f"{doc.doc_id}: family scope {scope} áp dụng mọi xe")
        return self


def _unique(label: str, values: list[str]) -> None:
    if duplicates := sorted(value for value, n in Counter(values).items() if n > 1):
        raise ValueError(f"{label} lặp: {duplicates}")


class Evidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    page: int | None = None
    text: str


class ValidityPeriod(BaseModel):
    """Một khoảng hiệu lực đã duyệt (docs/DATA.md mục 6); `models` là tên xe như văn bản ghi."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    period_id: str = Field(min_length=1)
    section: str
    valid_from: date | None = None
    valid_to: date | None = None
    end_condition: str | None = None
    date_basis: str
    date_precision: str | None = None
    models: list[str] = Field(default_factory=list)
    evidence: Evidence
    review_notes: str | None = None


class ValidityRow(BaseModel):
    """Một khoảng hiệu lực nhập trên trang admin; `models` là tên xe trong catalog."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    period_id: str = Field(min_length=1)
    section: str = Field(min_length=1)
    page: int | None = Field(default=None, ge=1)
    valid_from: date | None = None
    valid_to: date | None = None
    end_condition: str | None = None
    date_basis: str = Field(min_length=1)
    date_precision: str | None = None
    models: list[str] = Field(default_factory=list)
    evidence: str = Field(min_length=1)
    review_notes: str | None = None

    @model_validator(mode="after")
    def dates(self):
        if self.end_condition == "source_date_malformed":
            raise ValueError("ngày trong nguồn sai: sửa ngày và end_condition, hoặc xoá dòng")
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValueError("valid_to trước valid_from")
        return self


# File khoảng hiệu lực đã duyệt, tương đối DATA_DIR: reviewed/validity/<doc_id>.yaml
VALIDITY_DIR = Path("reviewed") / "validity"


class ValidityFile(_Frozen):
    """reviewed/validity/<doc_id>.yaml: các khoảng hiệu lực của một văn bản, gắn checksum nguồn."""

    doc_id: str = Field(pattern=VERSIONED_DOC_ID_PATTERN)
    checksum_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    review_status: Literal["reviewed"]
    reviewed_at: datetime | None = None
    effective_periods: list[ValidityPeriod]
