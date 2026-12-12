"""Download source PDFs and locate derived Markdown using sources.yaml."""

import argparse
import hashlib
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from scripts.scape.common.catalog import SourceEntry, write_source_manifest
from scripts.scape.common.http import download_source, is_vinfast_url
from scripts.scape.common.paths import source_path
from src.core.config import get_settings
from src.domain.documents import Document
from src.ingestion.validate import SUPPORTED_SUFFIXES

APP_DIR = Path(__file__).resolve().parents[1]


def _local_path(data_dir: Path, source: dict) -> Path:
    return source_path(data_dir / "raw", SourceEntry.model_validate(source))


def _download(source: dict, destination: Path) -> tuple[str, str]:
    result = download_source(
        source["source_uri"],
        destination,
        expected_checksum=source.get("checksum_sha256"),
        file_format=source["format"],
        allowed_url=is_vinfast_url,
    )
    return result.checksum_sha256, result.retrieved_at


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download official VinFast sources and populate checksum metadata"
    )
    parser.add_argument("--manifest", type=Path, help="Default: DATA_DIR/manifest/sources.yaml")
    parser.add_argument("--data-dir", type=Path, help="Override DATA_DIR from settings")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configured = args.data_dir or get_settings().data_dir
    data_dir = configured if configured.is_absolute() else APP_DIR / configured
    manifest_path = (
        (args.manifest if args.manifest.is_absolute() else APP_DIR / args.manifest)
        if args.manifest
        else data_dir / "manifest/sources.yaml"
    )
    payload = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "discovery" in payload:
        raise ValueError("Use scripts.scrape sales/warranty collect for combined catalogs")
    if not isinstance(payload, dict) or not isinstance(payload.get("sources"), list):
        raise ValueError("Manifest must contain a sources list")
    if not payload["sources"]:
        raise ValueError("Manifest sources list is empty")

    seen_ids: set[str] = set()
    for source in payload["sources"]:
        if not isinstance(source, dict):
            raise ValueError("Each source must be a mapping")
        doc_id = source.get("doc_id")
        SourceEntry.model_validate(source)
        if doc_id in seen_ids:
            raise ValueError(f"Duplicate doc_id: {doc_id}")
        seen_ids.add(doc_id)
        file_format = source.get("format")
        if file_format not in SUPPORTED_SUFFIXES:
            raise ValueError(f"{doc_id}: format must be pdf or markdown")

        local_path = _local_path(data_dir, source)
        expected = source.get("checksum_sha256")
        if local_path.is_file() and expected and source.get("retrieved_at"):
            local_digest = hashlib.sha256(local_path.read_bytes()).hexdigest()
            if local_digest == expected:
                Document.model_validate(source)
                print(f"present {doc_id}: {local_path} sha256={local_digest}")
                continue
            raise ValueError(
                f"{doc_id}: cached file checksum differs from manifest; "
                "inspect the file or use a new doc_id for a new version"
            )
        source_uri = source.get("source_uri")
        if (
            file_format == "markdown"
            and isinstance(source_uri, str)
            and urlsplit(source_uri).path.lower().endswith(".pdf")
        ):
            raise ValueError(
                f"{doc_id}: Markdown trích từ PDF chưa có trong derived/warranty-policies/; "
                "chạy scripts.extract_warranty_policies sau khi có PDF gốc"
            )
        if file_format == "markdown" and source.get("doc_type") == "manual":
            raise ValueError(
                f"{doc_id}: Markdown trích từ API chưa có trong raw/manuals/html/; "
                "chạy scripts.scrape manuals collect --kind html trước khi tải nguồn"
            )
        checksum, retrieved_at = _download(source, local_path)
        source["checksum_sha256"] = checksum
        source["retrieved_at"] = retrieved_at
        Document.model_validate(source)
        write_source_manifest(manifest_path, payload)
        print(f"downloaded {doc_id}: {local_path} sha256={checksum} retrieved_at={retrieved_at}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise SystemExit(f"Download failed: {exc}") from exc
