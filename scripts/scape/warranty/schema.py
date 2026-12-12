"""Combined discovery and document manifest for original warranty PDFs."""

from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from scripts.scape.common.catalog import SourceEntry
from scripts.scape.common.http import is_vinfast_url

VehicleGroup = Literal["cars", "motorcycles", "buses"]


def is_warranty_pdf(uri: str) -> bool:
    return is_vinfast_url(uri) and urlsplit(uri).path.lower().endswith(".pdf")


class WarrantyPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vehicle_group: VehicleGroup
    url: str


class WarrantyBook(SourceEntry):
    format: Literal["pdf"] = "pdf"
    doc_type: Literal["warranty_policy"] = "warranty_policy"


class BookDiscovery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vehicle_group: VehicleGroup
    source_pages: list[str]
    title: str
    applicability_text: str | None = None
    listed: bool = True
    status: Literal["discovered", "downloaded", "present", "error"] = "discovered"
    last_seen_at: datetime | None = None
    last_error: str | None = None
    final_uri: str | None = None
    bytes: int | None = Field(default=None, ge=1)
    legacy_slug: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    legacy_policy_doc_id: str | None = None


class WarrantyDiscovery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pages: list[WarrantyPage]
    documents: dict[str, BookDiscovery]
    discovered_at: datetime | None = None


class WarrantyManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[WarrantyBook]
    discovery: WarrantyDiscovery

    @model_validator(mode="after")
    def validate_catalog(self):
        ids = [source.doc_id for source in self.sources]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate warranty doc_id")
        if set(ids) != set(self.discovery.documents):
            raise ValueError("Warranty discovery metadata must match source doc_ids")
        urls = [source.source_uri for source in self.sources]
        if len(set(urls)) != len(urls):
            raise ValueError("Duplicate warranty PDF URL; keep one source per URL")
        checksums = [source.checksum_sha256 for source in self.sources if source.checksum_sha256]
        if len(set(checksums)) != len(checksums):
            raise ValueError("Duplicate warranty checksum")
        pages = {page.url: page.vehicle_group for page in self.discovery.pages}
        if not pages or len(pages) != len(self.discovery.pages):
            raise ValueError("Warranty discovery requires unique source pages")
        for uri in pages:
            if not is_vinfast_url(uri) or urlsplit(uri).hostname != "vinfastauto.com":
                raise ValueError("Warranty source pages must be official VinFast URLs")
        for source in self.sources:
            if not is_warranty_pdf(source.source_uri) or not source.title.strip():
                raise ValueError(f"Invalid warranty PDF source: {source.doc_id}")
            if any(
                isinstance(value, str) and "\x00" in value for value in source.model_dump().values()
            ):
                raise ValueError("Warranty metadata contains NUL")
            if source.retrieved_at is not None and source.retrieved_at.utcoffset() is None:
                raise ValueError("Warranty retrieved_at requires a timezone")
            meta = self.discovery.documents[source.doc_id]
            if not meta.source_pages or any(
                pages.get(uri) != meta.vehicle_group for uri in meta.source_pages
            ):
                raise ValueError(
                    "Warranty document references an unknown or mismatched source page"
                )
        return self


def load_warranty_manifest(path: Path) -> WarrantyManifest:
    return WarrantyManifest.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
