"""CLI: python -m scripts.scrape warranty {discover,collect}."""

import argparse
import copy
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import yaml

from scripts.scape.common.catalog import SourceEntry, write_source_manifest
from scripts.scape.common.paths import source_path
from scripts.scape.warranty.schema import WarrantyManifest, load_warranty_manifest
from src.core.config import get_settings
from src.ingestion.export import _atomic_write

from . import discovery, download

APP_DIR = Path(__file__).resolve().parents[3]


def _app_path(path: Path) -> Path:
    return path if path.is_absolute() else APP_DIR / path


def _report(path: Path, action: str, results: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(
        path,
        json.dumps(
            {
                "group": "warranty",
                "action": action,
                "updated_at": datetime.now(UTC).isoformat(),
                "counts": dict(Counter(item["status"] for item in results)),
                "documents": results,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tìm nguồn và tải sổ bảo hành PDF.")
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("discover", "collect"):
        command = commands.add_parser(action)
        command.add_argument("--data-dir", type=Path, help="Ghi đè DATA_DIR")
        command.add_argument(
            "--manifest", type=Path, help="Mặc định DATA_DIR/manifest/warranty_books.yaml"
        )
        command.add_argument("--out", type=Path, help="Đổi thư mục báo cáo; raw vẫn theo DATA_DIR")
        command.add_argument("--vehicle-group", choices=("cars", "motorcycles", "buses"))
        if action == "discover":
            command.add_argument(
                "--html-file", type=Path, help="Đọc HTML đã lưu; cần chọn một vehicle-group"
            )
        else:
            command.add_argument("--doc-id", action="append", help="Chọn doc_id, có thể lặp lại")
            command.add_argument("--model", help="Chọn tên mẫu xe chính xác")
            command.add_argument("--refresh", action="store_true", help="Kiểm tra lại PDF từ nguồn")
            command.add_argument(
                "--dry-run", action="store_true", help="Liệt kê, không tải/ghi file"
            )
    args = parser.parse_args(argv)
    if args.action == "discover" and args.html_file and not args.vehicle_group:
        parser.error("--html-file requires --vehicle-group")
    try:
        data_dir = _app_path(args.data_dir or get_settings().data_dir).resolve()
        path = (
            _app_path(args.manifest) if args.manifest else data_dir / "manifest/warranty_books.yaml"
        )
        payload = load_warranty_manifest(path).model_dump(mode="json", exclude_unset=True)
        if args.action == "collect":
            metadata = payload["discovery"]["documents"]
            selected = [
                source
                for source in payload["sources"]
                if metadata[source["doc_id"]].get("listed", True)
            ]
            if args.vehicle_group:
                selected = [
                    source
                    for source in selected
                    if metadata[source["doc_id"]]["vehicle_group"] == args.vehicle_group
                ]
            if args.model:
                selected = [source for source in selected if source.get("model") == args.model]
            if args.doc_id:
                unknown = set(args.doc_id) - {source["doc_id"] for source in selected}
                if unknown:
                    raise ValueError(
                        f"Unknown or unlisted warranty doc_id: {', '.join(sorted(unknown))}"
                    )
                selected = [source for source in selected if source["doc_id"] in args.doc_id]
            if not selected:
                raise ValueError("No warranty PDFs selected; run warranty discover first")
            if args.dry_run:
                for source in selected:
                    target = source_path(data_dir / "raw", SourceEntry.model_validate(source))
                    print(f"planned {source['doc_id']}: {target}")
                return 0
        started = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        output = _app_path(args.out) if args.out else data_dir / "processed/warranty"
        report_path = output / started / "report.json"
        results = []
        if args.action == "discover":
            pages = [
                page
                for page in payload["discovery"]["pages"]
                if not args.vehicle_group or page["vehicle_group"] == args.vehicle_group
            ]
            if not pages or (args.html_file and len(pages) != 1):
                raise ValueError("Select exactly one source page when using --html-file")
            for page in pages:
                try:
                    if args.html_file:
                        content = _app_path(args.html_file).read_bytes()
                        if len(content) > discovery.MAX_HTML_BYTES:
                            raise ValueError("Saved HTML exceeds size limit")
                        content = content.decode("utf-8-sig")
                    else:
                        content = discovery.fetch_page(page["url"])
                    updated, count = discovery.update_catalog(payload, page, content)
                    report_path.parent.mkdir(parents=True, exist_ok=True)
                    _atomic_write(report_path.parent / f"{page['vehicle_group']}.html", content)
                    write_source_manifest(path, updated)
                    payload = updated
                    result = {
                        "source_page": page["url"],
                        "status": "discovered",
                        "pdf_links": count,
                    }
                except (OSError, ValueError) as exc:
                    result = {"source_page": page["url"], "status": "error", "error": str(exc)}
                results.append(result)
                _report(report_path, args.action, results)
                print(f"{result['status']:10} {page['vehicle_group']}")
        else:
            for source in selected:
                identity = source["doc_id"]
                meta = payload["discovery"]["documents"][identity]
                old_source, old_meta = source.copy(), copy.deepcopy(meta)
                try:
                    result = download.collect(source, meta, data_dir, args.refresh)
                    source.update({key: result[key] for key in ("checksum_sha256", "retrieved_at")})
                    meta.update({key: result[key] for key in ("status", "bytes", "final_uri")})
                    meta.pop("last_error", None)
                    WarrantyManifest.model_validate(payload)
                    write_source_manifest(path, payload)
                except (OSError, ValueError) as exc:
                    source.clear()
                    source.update(old_source)
                    meta.clear()
                    meta.update(old_meta)
                    meta.update(status="error", last_error=str(exc))
                    result = {"doc_id": identity, "status": "error", "error": str(exc)}
                    write_source_manifest(path, payload)
                results.append(result)
                _report(report_path, args.action, results)
                print(f"{result['status']:10} {identity}")
        print(f"Report: {report_path}")
        return int(any(result["status"] == "error" for result in results))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"Warranty collection failed: {exc}", file=sys.stderr)
        return 1
