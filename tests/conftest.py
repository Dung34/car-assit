"""Synthetic input files only; these are not VinFast policy or evaluation data."""

import gzip
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from src.domain.documents import Document
from src.ingestion.validate import checksum_file


@pytest.fixture
def make_locator_snapshot(tmp_path):
    """Synthetic locators with acquisition metadata; no production requests."""
    sequence = 0

    def make(rows=None, *, retrieved_at="2026-11-06T09:00:00+07:00", compressed=False):
        nonlocal sequence
        sequence += 1
        if rows is None:
            rows = [
                {
                    "entity_id": "fixture-1",
                    "name": "Địa điểm giả lập",
                    "address": "Địa chỉ giả lập",
                    "bundle": "showroom",
                    "lat": "21.02",
                    "lng": "105.84",
                    "hotline": "0900000000",
                    "hotline_xdv": "1900000000",
                    "status": "1",
                    "province_id": "source-province",
                    "district_id": "source-district",
                    "multiple_type": ["2473", "2471", "2473"],
                    "open_time_service": "08:00",
                    "close_time_service": "18:00",
                }
            ]
        raw = json.dumps(
            {"data": rows, "method": "GET", "status": 200}, ensure_ascii=False
        ).encode()
        if compressed:
            raw = gzip.compress(raw)
        path = tmp_path / f"snapshot-{sequence}.json{'.gz' if compressed else ''}"
        path.write_bytes(raw)
        meta = tmp_path / f"snapshot-{sequence}.meta.json"
        meta.write_text(
            json.dumps(
                {
                    "source": "https://example.test/locators.json.gz",
                    "source_rows": len(rows),
                    "retrieved_at": retrieved_at,
                    "checksum_sha256": hashlib.sha256(raw).hexdigest(),
                }
            )
        )
        return path, meta

    return make


@pytest.fixture
def make_document():
    def make(path: Path, **overrides) -> Document:
        return Document.model_validate(
            {
                "doc_id": "fx-manual-vi",
                "title": "Tài liệu thử nghiệm",
                "source_uri": f"upload://{path.name}",
                "format": "pdf" if path.suffix == ".pdf" else "markdown",
                "doc_type": "manual",
                "model": "VF 8",
                "model_year": 2024,
                "checksum_sha256": checksum_file(path),
                "retrieved_at": datetime(2026, 11, 2, tzinfo=UTC),
                **overrides,
            }
        )

    return make


@pytest.fixture
def markdown_file(tmp_path):
    path = tmp_path / "manual.md"
    path.write_text(
        "# An toàn\nNội dung giả lập về áp suất lốp.\n\n"
        "## Kiểm tra\nĐây chỉ là dữ liệu kiểm thử.\n\n"
        "# Bảo dưỡng\nNội dung giả lập về bảo dưỡng.\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def pdf_file(tmp_path):
    path = tmp_path / "manual.pdf"
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_reference = writer._add_object(font)
    for content in ("Synthetic manual page one", "", "Synthetic page three"):
        page = writer.add_blank_page(width=612, height=792)
        if content:
            page[NameObject("/Resources")] = DictionaryObject(
                {
                    NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_reference}),
                }
            )
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 50 700 Td ({content}) Tj ET".encode("ascii"))
            page[NameObject("/Contents")] = writer._add_object(stream)
    writer.set_page_label(0, 2, style="/r")
    writer.write(path)
    return path
