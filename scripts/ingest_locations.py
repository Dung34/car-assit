"""CLI: python -m scripts.ingest_locations --input path/snapshot.json [--dry-run]."""

import argparse
import json
import sys
import uuid
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from src.core.config import get_settings
from src.core.files import atomic_write
from src.ingestion.locations import (
    NORMALIZER_VERSION,
    locator_provenance_path,
    prepare_locations,
    write_jsonl,
)
from src.storage.db import make_engine, make_session_factory
from src.storage.repositories.locations import PostgresLocationStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ingest cached VinFast locator JSON into locations"
    )
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument(
        "--provenance", type=Path, help="JSON metadata; mặc định sidecar *.meta.json"
    )
    parser.add_argument(
        "--out", type=Path, help="Thư mục chứa các lần ingest; mỗi lần tạo thư mục con"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Kiểm tra và xuất JSONL; không kết nối DB"
    )
    return parser


def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    if not args.dry_run and not settings.database_url:
        raise ValueError("Set DATABASE_URL in .env, or use --dry-run")
    prepared = prepare_locations(args.input, args.provenance or locator_provenance_path(args.input))
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    base = args.out or settings.data_dir / "processed" / "vinfast_locators" / "ingest"
    output = base / run_id
    output.mkdir(parents=True)
    report = {
        "run_id": run_id,
        "status": "prepared",
        "normalizer_version": NORMALIZER_VERSION,
        "input": str(args.input.resolve()),
        "provenance": prepared.provenance.model_dump(mode="json"),
        "source_rows": prepared.source_rows,
        "accepted": len(prepared.records),
        "needs_review": sum(record.needs_review for record in prepared.records),
        "quality_issue_counts": dict(
            Counter(issue for record in prepared.records for issue in record.quality_issues)
        ),
        "rejected": len(prepared.rejected),
        "duplicate_rows": prepared.duplicate_rows,
        "out_of_scope": prepared.out_of_scope,
        "report_path": str((output / "report.json").resolve()),
    }
    write_jsonl(output / "normalized.jsonl", (r.model_dump(mode="json") for r in prepared.records))
    write_jsonl(output / "rejected.jsonl", prepared.rejected)
    exit_code = 0
    if not prepared.records:
        report["status"] = "rejected"
        exit_code = 1
    elif args.dry_run:
        report["status"] = "dry_run"
    else:
        engine = None
        try:
            engine = make_engine(settings.database_url)
            store = PostgresLocationStore(make_session_factory(engine))
            report.update(asdict(store.write_many(prepared.records)))
            report["status"] = "stored_with_rejections" if prepared.rejected else "stored"
        except SQLAlchemyError:
            report["status"] = "database_error"
            atomic_write(output / "report.json", json.dumps(report, ensure_ascii=False, indent=2))
            raise
        finally:
            if engine is not None:
                engine.dispose()
    atomic_write(output / "report.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False))
    return exit_code


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except SQLAlchemyError:
        print(
            "Database operation failed; check DATABASE_URL and run alembic upgrade head",
            file=sys.stderr,
        )
    except (ValueError, OSError, EOFError) as exc:
        print(f"Locator ingestion failed: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
