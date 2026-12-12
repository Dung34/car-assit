"""CLI: python -m scripts.scrape manuals {discover,collect}."""

import argparse
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path

import yaml

from scripts.scape.common.catalog import write_source_manifest
from src.core.config import get_settings

from . import api, discovery, html, pdf
from .storage import (
    atomic_json,
    document_id,
    load_documents,
    load_survey,
    manual_path,
    now,
    publish,
    validate_survey,
)

APP_DIR = Path(__file__).resolve().parents[3]


def _app_path(path: Path) -> Path:
    return path if path.is_absolute() else APP_DIR / path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Thu thập hướng dẫn sử dụng PDF và HTML.")
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("discover", "collect"):
        command = commands.add_parser(action)
        command.add_argument("--data-dir", type=Path, help="Ghi đè DATA_DIR")
        command.add_argument("--out", type=Path, help="Thư mục báo cáo; raw vẫn theo DATA_DIR")
        command.add_argument(
            "--delay",
            type=float,
            default=0.2,
            help="Khoảng cách giữa request API (giây, tối thiểu 0.1)",
        )
        if action == "collect":
            command.add_argument("--model", action="append", help="Chọn model_name, có thể lặp lại")
            command.add_argument("--kind", choices=("all", "pdf", "html"), default="all")
            command.add_argument("--refresh", action="store_true", help="Tải lại các chương HTML")
            command.add_argument(
                "--workers", type=int, default=3, help="Số xe HTML song song (1-6)"
            )
            command.add_argument(
                "--dry-run", action="store_true", help="Liệt kê, không tải/ghi file"
            )
    args = parser.parse_args(argv)
    if args.delay < 0.1:
        parser.error("delay must be at least 0.1 seconds")
    if args.action == "collect" and not 1 <= args.workers <= 6:
        parser.error("workers must be 1-6")
    try:
        data_dir = _app_path(args.data_dir or get_settings().data_dir).resolve()
        survey_path = data_dir / "manifest/manual_survey.yaml"
        documents_path = data_dir / "manifest/manuals.yaml"
        survey = load_survey(survey_path) if survey_path.exists() else {"manuals": []}
        documents = load_documents(documents_path)
        limiter = api.RateLimiter(args.delay)
        if args.action == "collect":
            selected = discovery.select(survey, args.kind, args.model)
            if not selected:
                raise ValueError("No manuals selected; run manuals discover first")
            if args.dry_run:
                for item in selected:
                    path = manual_path(data_dir, item)
                    print(f"planned {item['model_name']} {item['year']}: {path}")
                return 0
        started = datetime.now(UTC)
        out = _app_path(args.out) if args.out else data_dir / "processed/manuals"
        report_path = out / started.strftime("%Y%m%dT%H%M%S%fZ") / "report.json"
        if args.action == "discover":
            survey = discovery.discover(survey, limiter)
            validate_survey(survey)
            write_source_manifest(survey_path, survey)
            counts = dict(Counter(item["status"] for item in survey["manuals"]))
            atomic_json(
                report_path,
                {
                    "group": "manuals",
                    "action": "discover",
                    "updated_at": now(),
                    "counts": counts,
                    "documents": survey["manuals"],
                },
            )
            print(f"Survey: {survey_path}; {counts}")
            print(f"Report: {report_path}")
            return int(bool(counts.get("error")))

        results = []
        existing = {doc["doc_id"]: doc for doc in documents["sources"]}

        def record(item: dict, result: dict) -> None:
            if result["status"] in {"complete", "downloaded", "present"}:
                try:
                    publish(documents_path, documents, item, result)
                except (OSError, ValueError) as exc:
                    result = result | {"status": "error", "error": str(exc)}
            item["collection"] = result
            survey["collection_updated_at"] = now()
            results.append(result)
            write_source_manifest(survey_path, survey)
            atomic_json(
                report_path,
                {
                    "group": "manuals",
                    "action": "collect",
                    "started_at": started.isoformat(),
                    "updated_at": now(),
                    "selection_rule": "all PDF entries; HTML only for the latest year per model",
                    "counts": dict(Counter(result["status"] for result in results)),
                    "documents": results,
                },
            )
            print(f"{result['status']:10} {item['model_name']} {item['year']}")

        for item in selected:
            if item["status"] != "pdf":
                continue
            try:
                result = pdf.collect(item, data_dir, existing.get(document_id(item)))
            except (OSError, ValueError) as exc:
                result = {"doc_id": document_id(item), "status": "error", "error": str(exc)}
            record(item, result)
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = {
                executor.submit(
                    html.collect,
                    item,
                    data_dir,
                    limiter,
                    args.refresh,
                    existing.get(document_id(item)),
                ): item
                for item in selected
                if item["status"] == "html_only"
            }
            for future in as_completed(futures):
                item = futures[future]
                record(item, future.result())
        print(f"Report: {report_path}")
        return int(any(result["status"] in {"error", "incomplete"} for result in results))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"Manual collection failed: {exc}", file=sys.stderr)
        return 1
