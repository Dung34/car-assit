"""CLI: python -m scripts.scrape sales {discover,collect}."""

import argparse
import copy
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import yaml

from scripts.scape.common.catalog import SourceEntry, write_source_manifest
from scripts.scape.common.paths import source_path
from scripts.scape.sales.schema import SalesManifest, load_sales_manifest
from src.core.config import get_settings

from . import discovery, download

APP_DIR = Path(__file__).resolve().parents[3]


def _app_path(path: Path) -> Path:
    return path if path.is_absolute() else APP_DIR / path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tìm và tải PDF chính sách bán hàng.")
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("discover", "collect"):
        command = commands.add_parser(action)
        command.add_argument("--data-dir", type=Path, help="Ghi đè DATA_DIR")
        command.add_argument(
            "--manifest", type=Path, help="Mặc định DATA_DIR/manifest/sales_policies.yaml"
        )
        command.add_argument(
            "--year", type=int, action="append", help="Mặc định theo catalog: 2026"
        )
        command.add_argument("--vehicle-group", choices=("cars", "motorcycles"))
        if action == "discover":
            command.add_argument(
                "--browser", action="store_true", help="Đọc trang bằng Chrome/Playwright"
            )
            command.add_argument("--headed", action="store_true", help="Hiện cửa sổ Chrome")
            command.add_argument("--html-file", type=Path, help="Đọc trang đã lưu, không gọi mạng")
        else:
            command.add_argument("--doc-id", action="append", help="Chọn tài liệu cụ thể")
            command.add_argument("--limit", type=int, help="Giới hạn số PDF xử lý")
            command.add_argument("--refresh", action="store_true", help="Kiểm tra lại PDF từ nguồn")
            command.add_argument(
                "--dry-run", action="store_true", help="Liệt kê, không tải/ghi file"
            )
    args = parser.parse_args(argv)
    if args.year and any(year < 2018 or year > 2100 for year in args.year):
        parser.error("year must be between 2018 and 2100")
    if args.action == "discover":
        if args.browser and args.html_file:
            parser.error("--browser and --html-file cannot be used together")
        if args.headed and not args.browser:
            parser.error("--headed requires --browser")
    elif args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    try:
        data_dir = _app_path(args.data_dir or get_settings().data_dir).resolve()
        path = (
            _app_path(args.manifest) if args.manifest else data_dir / "manifest/sales_policies.yaml"
        )
        catalog = load_sales_manifest(path)
        payload = catalog.model_dump(mode="json", exclude_unset=True)
        payload.setdefault("validity", {})
        payload["discovery"].setdefault("root_url", catalog.discovery.root_url)
        years = list(dict.fromkeys(args.year or catalog.discovery.archive_years))
        groups = [args.vehicle_group] if args.vehicle_group else catalog.discovery.vehicle_groups
        if args.action == "discover":
            records, pages = discovery.scan(
                payload,
                years,
                groups,
                browser=args.browser,
                headed=args.headed,
                html_file=_app_path(args.html_file) if args.html_file else None,
            )
            updated = discovery.update_catalog(payload, records, pages, years, groups)
            write_source_manifest(path, updated)
            for page in pages:
                print(
                    f"{page['status']:10} {page['source_page']} "
                    f"{page.get('error') or str(page.get('pdf_links', 0)) + ' PDF links'}"
                )
            summary = updated["discovery"]["last_run"]
            for scope in summary["missing_scopes"]:
                print(f"missing    {scope}", file=sys.stderr)
            print(f"Discovered {summary['unique_pdf_urls']} unique PDF URLs; catalog: {path}")
            return int(not summary["complete"])

        metadata = payload["discovery"]["documents"]
        selected = [
            source
            for source in payload["sources"]
            if any(
                row["vehicle_group"] in groups
                and row["archive_year"] in years
                and row.get("listed", True)
                for row in metadata[source["doc_id"]]["occurrences"]
            )
        ]
        if args.doc_id:
            unknown = set(args.doc_id) - {source["doc_id"] for source in selected}
            if unknown:
                raise ValueError(
                    f"Unknown or out-of-scope sales doc_id: {', '.join(sorted(unknown))}"
                )
            selected = [source for source in selected if source["doc_id"] in args.doc_id]
        if args.limit is not None:
            selected = selected[: args.limit]
        if not selected:
            raise ValueError("No sales PDFs selected; run sales discover first")
        if args.dry_run:
            for source in selected:
                target = source_path(data_dir / "raw", SourceEntry.model_validate(source))
                print(f"planned {source['doc_id']}: {target}")
            return 0
        results = []
        for source in selected:
            identity = source["doc_id"]
            meta = metadata[identity]
            old_source, old_meta = source.copy(), copy.deepcopy(meta)
            try:
                result = download.collect(source, meta, data_dir, args.refresh)
                source.update({key: result[key] for key in ("checksum_sha256", "retrieved_at")})
                meta.update(
                    download_status=result["status"],
                    bytes=result["bytes"],
                    final_uri=result["final_uri"],
                )
                meta.pop("last_error", None)
                SalesManifest.model_validate(payload)
            except (OSError, ValueError) as exc:
                source.clear()
                source.update(old_source)
                meta.clear()
                meta.update(old_meta)
                meta.update(download_status="error", last_error=str(exc))
                result = {"doc_id": identity, "status": "error", "error": str(exc)}
            results.append(result)
            payload["discovery"]["last_run"] = {
                "action": "collect",
                "updated_at": datetime.now(UTC).isoformat(),
                "counts": dict(Counter(row["status"] for row in results)),
                "documents": results,
            }
            write_source_manifest(path, payload)
            print(f"{result['status']:10} {identity} {result.get('error', '')}")
        print(f"Collection: {payload['discovery']['last_run']['counts']}; catalog: {path}")
        return int(any(row["status"] == "error" for row in results))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"Sales collection failed: {exc}", file=sys.stderr)
        return 1
