"""Thu thập brochure PDF từ manifest riêng; raw và báo cáo được lưu theo nhóm."""

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import yaml

from scripts.scape.common.catalog import SourceEntry, write_source_manifest
from scripts.scape.common.http import download_source, is_vinfast_url
from scripts.scape.common.paths import source_path
from src.core.config import get_settings
from src.domain.documents import Document
from src.ingestion.export import _atomic_write
from src.ingestion.validate import checksum_file

APP_DIR = Path(__file__).resolve().parents[2]


def _app_path(path: Path) -> Path:
    return path if path.is_absolute() else APP_DIR / path


def _load_brochures(path: Path) -> dict:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or set(payload) != {"sources"}:
        raise ValueError("Brochure manifest must contain only a sources list")
    sources = payload["sources"]
    if not isinstance(sources, list) or not sources:
        raise ValueError("Brochure sources must be a non-empty list")
    ids, checksums = set(), set()
    for source in sources:
        entry = SourceEntry.model_validate(source)
        if not entry.title.strip() or any(
            isinstance(value, str) and "\x00" in value for value in source.values()
        ):
            raise ValueError(f"{entry.doc_id}: invalid brochure metadata")
        if entry.format != "pdf" or entry.doc_type != "spec_sheet":
            raise ValueError(f"{entry.doc_id}: brochures only accepts PDF spec_sheet entries")
        if not is_vinfast_url(entry.source_uri):
            raise ValueError(f"{entry.doc_id}: source_uri is not an approved VinFast URL")
        if entry.retrieved_at is not None and entry.retrieved_at.utcoffset() is None:
            raise ValueError(f"{entry.doc_id}: retrieved_at requires a timezone")
        if entry.doc_id in ids:
            raise ValueError(f"Duplicate doc_id: {entry.doc_id}")
        if entry.checksum_sha256 is not None:
            if entry.checksum_sha256 in checksums:
                raise ValueError(f"Duplicate checksum: {entry.doc_id}")
            checksums.add(entry.checksum_sha256)
        ids.add(entry.doc_id)
    return payload


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _collect(source: dict, data_dir: Path) -> dict:
    entry = SourceEntry.model_validate(source)
    path = source_path(data_dir / "raw", entry)
    meta_path = path.with_suffix(".meta.json")
    if path.is_file():
        checksum = checksum_file(path)
        expected = entry.checksum_sha256
        retrieved_at = entry.retrieved_at.isoformat() if entry.retrieved_at else None
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        if not isinstance(meta, dict):
            raise ValueError("Invalid brochure sidecar")
        if not expected or not retrieved_at:
            # Recover a completed download if the manifest update was interrupted.
            if meta.get("source_uri") != entry.source_uri or not meta.get("retrieved_at"):
                raise ValueError("Existing PDF has no verified acquisition metadata; inspect it")
            expected = expected or meta.get("checksum_sha256")
            retrieved_at = retrieved_at or meta["retrieved_at"]
            if meta.get("checksum_sha256") != checksum:
                raise ValueError("Existing PDF checksum differs from its sidecar")
        if checksum != expected:
            raise ValueError("Local checksum differs from manifest; inspect the existing PDF")
        final_uri = meta.get("final_uri")
        status = "present"
    else:
        result = download_source(
            entry.source_uri,
            path,
            expected_checksum=entry.checksum_sha256,
            file_format="pdf",
            allowed_url=is_vinfast_url,
        )
        checksum, retrieved_at = result.checksum_sha256, result.retrieved_at
        final_uri = result.final_uri
        status = "downloaded"
    completed = source | {"checksum_sha256": checksum, "retrieved_at": retrieved_at}
    Document.model_validate(completed)
    metadata = {
        "doc_id": entry.doc_id,
        "source_uri": entry.source_uri,
        "final_uri": final_uri,
        "checksum_sha256": checksum,
        "retrieved_at": retrieved_at,
        "bytes": path.stat().st_size,
    }
    _write_json(meta_path, metadata)
    source.update(completed)
    return metadata | {"status": status, "local_path": str(path.relative_to(data_dir))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest", type=Path, help="Manifest brochure; mặc định DATA_DIR/manifest/brochures.yaml"
    )
    parser.add_argument("--data-dir", type=Path, help="Ghi đè DATA_DIR")
    parser.add_argument("--doc-id", action="append", help="Chọn doc_id cụ thể (có thể lặp lại)")
    parser.add_argument(
        "--out", type=Path, help="Thư mục báo cáo; mặc định DATA_DIR/processed/brochures"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Kiểm tra và liệt kê; không tải hoặc ghi file"
    )
    args = parser.parse_args(argv)
    try:
        data_dir = _app_path(args.data_dir or get_settings().data_dir).resolve()
        manifest = (
            _app_path(args.manifest) if args.manifest else data_dir / "manifest/brochures.yaml"
        )
        payload = _load_brochures(manifest)
        sources = payload["sources"]
        if args.doc_id:
            unknown = set(args.doc_id) - {source["doc_id"] for source in sources}
            if unknown:
                raise ValueError(f"Unknown brochure doc_id: {', '.join(sorted(unknown))}")
            sources = [source for source in sources if source["doc_id"] in args.doc_id]
        if args.dry_run:
            for source in sources:
                path = source_path(data_dir / "raw", SourceEntry.model_validate(source))
                print(f"planned {source['doc_id']}: {path}")
            return 0
        started = datetime.now(UTC)
        output = _app_path(args.out) if args.out else data_dir / "processed/brochures"
        report_path = output / started.strftime("%Y%m%dT%H%M%S%fZ") / "report.json"
        results = []
        for source in sources:
            previous = source.copy()
            try:
                result = _collect(source, data_dir)
                if any(
                    other is not source
                    and other.get("checksum_sha256") == result["checksum_sha256"]
                    for other in payload["sources"]
                ):
                    raise ValueError("Downloaded PDF duplicates another brochure in the manifest")
                write_source_manifest(manifest, payload)
            except (OSError, ValueError) as exc:
                source.clear()
                source.update(previous)
                result = {"doc_id": source["doc_id"], "status": "error", "error": str(exc)}
            results.append(result)
            _write_json(
                report_path,
                {
                    "group": "brochures",
                    "manifest": str(manifest),
                    "started_at": started.isoformat(),
                    "updated_at": datetime.now(UTC).isoformat(),
                    "counts": dict(Counter(item["status"] for item in results)),
                    "documents": results,
                },
            )
            print(f"{result['status']:10} {source['doc_id']}")
        print(f"Report: {report_path}")
        return int(any(result["status"] == "error" for result in results))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"Brochure collection failed: {exc}", file=sys.stderr)
        return 1
