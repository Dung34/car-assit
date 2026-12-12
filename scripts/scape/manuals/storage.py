"""Manual identity, local artifacts and atomic collector output."""

import gzip
import hashlib
import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import yaml

from scripts.scape.common.catalog import SourceEntry, write_source_manifest
from scripts.scape.common.paths import artifact_path
from src.domain.documents import DOC_ID_PATTERN, Document
from src.ingestion.validate import checksum_file

from .api import is_manual_pdf


def now() -> str:
    return datetime.now(UTC).isoformat()


def atomic_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
            temporary = output.name
            output.write(content)
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def atomic_json(path: Path, payload: dict, *, compress: bool = False) -> None:
    content = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    atomic_bytes(path, gzip.compress(content) if compress else content)


def document_id(item: dict) -> str:
    if item.get("doc_id"):
        return item["doc_id"]
    name = item["model_code"] if item["status"] == "pdf" else item["model_name"]
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "model"
    return f"{slug}-{item['year']}-{hashlib.sha256(name.encode()).hexdigest()[:8]}"


def manual_path(data_dir: Path, item: dict) -> Path:
    file_format = "pdf" if item["status"] == "pdf" else "markdown"
    return artifact_path(data_dir / "raw", document_id(item), file_format, "manual")


def load_survey(path: Path) -> dict:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    return validate_survey(payload)


def validate_survey(payload: dict) -> dict:
    if not isinstance(payload, dict) or not isinstance(payload.get("manuals"), list):
        raise ValueError("Manual survey must contain a manuals list; run manuals discover first")
    keys, ids = set(), set()
    for item in payload["manuals"]:
        if not isinstance(item, dict):
            raise ValueError("Invalid manual survey entry")
        for field in ("model_name", "model_code"):
            if (
                not isinstance(item.get(field), str)
                or not item[field].strip()
                or "\x00" in item[field]
            ):
                raise ValueError(f"Invalid {field} in manual survey")
        if not re.fullmatch(r"20[0-9]{2}", str(item.get("year"))):
            raise ValueError("Invalid manual year")
        if int(item["year"]) < 2018:
            raise ValueError("Manual year must be at least 2018")
        if item.get("status") not in {"pdf", "html_only", "no_content", "error"}:
            raise ValueError("Invalid manual survey status")
        if item["status"] == "pdf" and not is_manual_pdf(item.get("pdf_url")):
            raise ValueError("Invalid PDF URL in manual survey")
        key = (item["model_name"], int(item["year"]))
        identity = document_id(item)
        if (
            not isinstance(identity, str)
            or not re.fullmatch(DOC_ID_PATTERN, identity)
            or len(identity) > 80
        ):
            raise ValueError("Invalid manual doc_id")
        if key in keys or identity in ids:
            raise ValueError("Duplicate manual model/year or doc_id")
        keys.add(key)
        ids.add(identity)
    return payload


def load_documents(path: Path) -> dict:
    if not path.exists():
        return {"sources": []}
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if (
        not isinstance(payload, dict)
        or set(payload) != {"sources"}
        or not isinstance(payload["sources"], list)
    ):
        raise ValueError("manuals.yaml must contain only a sources list")
    entries = [SourceEntry.model_validate(item) for item in payload["sources"]]
    if any(entry.checksum_sha256 is None or entry.retrieved_at is None for entry in entries):
        raise ValueError(
            "manuals.yaml only registers completed documents; "
            "pending entries belong in manual_survey.yaml"
        )
    if any(doc.doc_type != "manual" or doc.format not in {"pdf", "markdown"} for doc in entries):
        raise ValueError("manuals.yaml only accepts PDF/Markdown manual documents")
    if len({doc.doc_id for doc in entries}) != len(entries):
        raise ValueError("Duplicate manual doc_id")
    if len({doc.checksum_sha256 for doc in entries}) != len(entries):
        raise ValueError("Duplicate manual checksum")
    return payload


def migrate_artifact(old: Path, new: Path, expected: str | None) -> None:
    """Adopt an existing verified artifact from the previous layout."""
    if not new.exists() and old.is_file():
        if not expected or checksum_file(old) != expected:
            raise ValueError(f"Cannot migrate unverified manual: {old.name}")
        new.parent.mkdir(parents=True, exist_ok=True)
        old.replace(new)


def publish(path: Path, payload: dict, item: dict, result: dict) -> None:
    """Register only complete artifacts, preserving existing semantic metadata."""
    doc_id = result["doc_id"]
    prior = next((doc for doc in payload["sources"] if doc["doc_id"] == doc_id), None)
    if prior and prior["checksum_sha256"] != result["checksum_sha256"]:
        raise ValueError("Manual content changed; register a new document version")
    if any(
        doc["doc_id"] != doc_id and doc["checksum_sha256"] == result["checksum_sha256"]
        for doc in payload["sources"]
    ):
        raise ValueError("Manual duplicates another document checksum")
    source = prior or {
        "doc_id": doc_id,
        "title": f"Hướng dẫn sử dụng VinFast {item['model_name']} (mục {item['year']})",
        "doc_type": "manual",
        "model": item["model_name"],
        "model_year": int(item["year"]),
        "language": "vi",
        "effective_date": None,
        "license_note": "Hướng dẫn sử dụng công khai từ cổng OM chính thức VinFast.",
    }
    source = source | {
        key: result[key] for key in ("source_uri", "format", "checksum_sha256", "retrieved_at")
    }
    Document.model_validate(source)
    updated = [source if doc["doc_id"] == doc_id else doc for doc in payload["sources"]]
    if prior is None:
        updated.append(source)
    write_source_manifest(path, {"sources": updated})
    payload["sources"] = updated
