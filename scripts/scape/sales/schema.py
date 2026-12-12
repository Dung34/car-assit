"""Combined catalog for sales-policy PDFs, discovery context and reviewed validity."""

import re
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from scripts.scape.common.catalog import SourceEntry
from scripts.scape.common.http import is_vinfast_url

VehicleGroup = Literal["cars", "motorcycles"]
ROOT_URL = "https://vinfastauto.com/vn_vi/hop-dong-va-chinh-sach/chinh-sach"
GROUP_PATHS = {"cars": "cho-xe-oto", "motorcycles": "cho-xe-may-dien"}


def sales_page_scope(uri: str) -> tuple[str | None, int | None]:
    path = urlsplit(uri).path.rstrip("/")
    for group, segment in GROUP_PATHS.items():
        base = f"{urlsplit(ROOT_URL).path}/{segment}"
        if path == base:
            return group, None
        if path.startswith(base + "/"):
            tail = path[len(base) + 1 :]
            if re.fullmatch(r"\d{4}", tail) and 2018 <= int(tail) <= 2100:
                return group, int(tail)
    return None, None


def is_sales_page(uri: str) -> bool:
    url = urlsplit(uri)
    return (
        is_vinfast_url(uri)
        and url.hostname == "vinfastauto.com"
        and (
            url.path.rstrip("/") == urlsplit(ROOT_URL).path or sales_page_scope(uri)[0] is not None
        )
    )


def is_sales_pdf(uri: str) -> bool:
    return is_vinfast_url(uri) and urlsplit(uri).path.lower().endswith(".pdf")


class SalesSource(SourceEntry):
    format: Literal["pdf"] = "pdf"
    doc_type: Literal["sales_policy"] = "sales_policy"


class SalesOccurrence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vehicle_group: VehicleGroup
    archive_year: int = Field(ge=2018, le=2100)
    source_page: str
    source_title: str
    listed: bool = True


class SalesDocumentDiscovery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    occurrences: list[SalesOccurrence]
    download_status: Literal["discovered", "downloaded", "present", "error"] = "discovered"
    bytes: int | None = Field(default=None, ge=1)
    final_uri: str | None = None
    last_error: str | None = None
    last_seen_at: datetime | None = None
    legacy_archive_years: list[int] = Field(default_factory=list)


class SalesDiscovery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    root_url: str = ROOT_URL
    archive_years: list[int] = Field(default_factory=lambda: [2026])
    vehicle_groups: list[VehicleGroup] = Field(default_factory=lambda: ["cars", "motorcycles"])
    documents: dict[str, SalesDocumentDiscovery]
    last_run: dict | None = None


class SalesValidity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    checksum_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    validity_review_status: Literal["reviewed"]
    validity_reviewed_at: datetime
    effective_periods: list[dict]


class SalesManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[SalesSource]
    discovery: SalesDiscovery
    validity: dict[str, SalesValidity] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_catalog(self):
        ids = [source.doc_id for source in self.sources]
        if len(set(ids)) != len(ids) or set(ids) != set(self.discovery.documents):
            raise ValueError("Sales discovery metadata must match unique source doc_ids")
        urls = [source.source_uri for source in self.sources]
        if len(set(urls)) != len(urls):
            raise ValueError("Duplicate sales PDF URL")
        checksums = [source.checksum_sha256 for source in self.sources if source.checksum_sha256]
        if len(set(checksums)) != len(checksums):
            raise ValueError("Duplicate sales PDF checksum")
        if not is_sales_page(self.discovery.root_url):
            raise ValueError("Sales root_url must be an official sales-policy page")
        if (
            not self.discovery.archive_years
            or not self.discovery.vehicle_groups
            or any(year < 2018 or year > 2100 for year in self.discovery.archive_years)
        ):
            raise ValueError("Sales discovery requires valid year and vehicle-group scopes")
        if not set(self.validity).issubset(ids):
            raise ValueError("Validity references an unknown sales document")
        for source in self.sources:
            if not is_sales_pdf(source.source_uri) or not source.title.strip():
                raise ValueError(f"Invalid sales PDF source: {source.doc_id}")
            if any(
                isinstance(value, str) and "\x00" in value for value in source.model_dump().values()
            ):
                raise ValueError("Sales source metadata contains NUL")
            if source.retrieved_at is not None and source.retrieved_at.utcoffset() is None:
                raise ValueError("Sales retrieved_at requires a timezone")
            meta = self.discovery.documents[source.doc_id]
            if not meta.occurrences:
                raise ValueError("Sales PDF requires at least one discovery occurrence")
            keys = [
                (row.vehicle_group, row.archive_year, row.source_page) for row in meta.occurrences
            ]
            if len(set(keys)) != len(keys) or any(
                not is_sales_page(row.source_page) for row in meta.occurrences
            ):
                raise ValueError("Invalid or duplicate sales discovery occurrence")
            for row in meta.occurrences:
                group, year = sales_page_scope(row.source_page)
                if (group is not None and group != row.vehicle_group) or (
                    year is not None and year != row.archive_year
                ):
                    raise ValueError("Sales occurrence differs from its page group/year")
            if any(year < 2018 or year > 2100 for year in meta.legacy_archive_years):
                raise ValueError("Invalid legacy sales archive year")
            validity = self.validity.get(source.doc_id)
            if validity and validity.checksum_sha256 != source.checksum_sha256:
                raise ValueError("Reviewed validity checksum differs from the source PDF")
        return self


def load_sales_manifest(path: Path) -> SalesManifest:
    return SalesManifest.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
