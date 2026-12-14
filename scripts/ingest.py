"""Ingest phiên bản tài liệu đã import từ registry, hoặc export snapshot active cho eval.

Chạy từ thư mục gốc repo: python -m scripts.ingest --help. Danh mục phiên bản nạp bằng
`scripts.registry import`; file nguồn đọc từ DATA_DIR theo `src/ingestion/source_paths.py`
(`scripts.registry download`, `scripts.fetch_om`, collector `scripts.scrape` ghi vào đó).
"""

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from src.core.config import Settings, load_config
from src.core.errors import AppError
from src.ingestion.brochure.vlm import make_page_reader
from src.ingestion.export import export_snapshot
from src.ingestion.source_paths import source_path
from src.ingestion.wiring import build_ingestion, make_chunker
from src.retrieval.embedder import make_embedder
from src.retrieval.indexer import VectorIndexer
from src.storage.db import make_engine, make_session_factory, schema_error
from src.storage.repositories.documents import PostgresDocumentStore
from src.storage.repositories.registry import RegistryStore
from src.storage.repositories.snapshots import SnapshotStore
from src.storage.vector_store import PgVectorStore

APP_DIR = Path(__file__).resolve().parents[1]


def _app_path(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else APP_DIR / path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Ingest phiên bản đã import từ registry, hoặc export snapshot cho eval"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--export-only", action="store_true", help="Export snapshot active ra processed/ (cho eval)"
    )
    mode.add_argument(
        "--doc",
        action="append",
        help="Ingest (lại) phiên bản theo doc_id (lặp lại để chọn nhiều)",
    )
    mode.add_argument(
        "--pending",
        action="store_true",
        help="Ingest mọi phiên bản có file nguồn trên máy nhưng chưa có chunk theo config hiện tại",
    )
    parser.add_argument(
        "--embed",
        action="store_true",
        help="Embed sau khi lưu (cần key embedding)",
    )
    parser.add_argument(
        "--profile",
        choices=["standard", "brochure_vlm"],
        default="standard",
        help="brochure_vlm: đọc PDF bằng Gemini (ingestion/brochure)",
    )
    parser.add_argument("--env-file", type=Path, default=APP_DIR / ".env")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument(
        "--reviewed-ocr",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Use pinned reviewed OCR pages; also enabled by REVIEWED_OCR=1 in .env",
    )
    return parser


def run(args: argparse.Namespace) -> int:
    overrides = {
        key: value
        for key, value in {
            "config_path": args.config,
            "data_dir": args.data_dir,
            "reviewed_ocr": getattr(args, "reviewed_ocr", None),
        }.items()
        if value is not None
    }
    settings = Settings(_env_file=_app_path(args.env_file), **overrides)
    settings = settings.model_copy(
        update={
            "config_path": _app_path(settings.config_path),
            "data_dir": _app_path(settings.data_dir),
        }
    )
    if not settings.database_url:
        raise ValueError("Set DATABASE_URL in .env")
    load_config(settings.config_path)  # Config sai thì dừng trước khi kết nối DB
    data_dir = settings.data_dir
    engine = make_engine(settings.database_url)
    try:
        if error := schema_error(engine):  # Mọi chế độ đều ghi DB (hoặc đọc theo schema)
            print(f"Không chạy được: {error}", file=sys.stderr)
            return 1
        sessions = make_session_factory(engine)
        if args.doc or args.pending:
            return _ingest_versions(args, settings, sessions)
        snapshots = SnapshotStore(sessions)
        snapshot_id = snapshots.active_id()
        if snapshot_id is None:
            print("Chưa có snapshot active; chạy scripts.tool_data sync trước", file=sys.stderr)
            return 1
        documents, chunks, versions = snapshots.contents(snapshot_id)
        snapshot = export_snapshot(
            snapshot_id, documents, chunks, data_dir / "processed", versions=versions
        )
        print(
            json.dumps(
                {
                    "snapshot_id": snapshot["snapshot_id"],
                    "num_documents": snapshot["num_documents"],
                    "num_chunks": snapshot["num_chunks"],
                    "output_dir": str(data_dir / "processed"),
                },
                ensure_ascii=False,
            )
        )
    finally:
        engine.dispose()
    return 0


def _ingest_versions(args, settings: Settings, sessions) -> int:
    """Chạy pipeline cho từng phiên bản; một phiên bản lỗi không dừng các phiên bản sau."""
    store = PostgresDocumentStore(sessions)
    raw_dir = settings.data_dir / "raw"
    if args.pending:
        registry = RegistryStore(sessions)
        chunked = registry.chunked_documents(make_chunker(settings).config_hash())
        ids = sorted(
            row["doc_id"]
            for row in registry.overview()
            if row["status"] != "retired" and row["doc_id"] not in chunked
        )
    else:
        ids = args.doc
    indexer = (
        VectorIndexer(make_embedder(settings), PgVectorStore(sessions)) if args.embed else None
    )
    pipeline = build_ingestion(
        settings,
        store,
        indexer=indexer,
        brochure_reader=make_page_reader(settings) if args.profile == "brochure_vlm" else None,
    )
    failed = 0
    for doc_id in ids:
        document = store.get_document(doc_id)
        if document is None:
            print(json.dumps({"doc_id": doc_id, "status": "unknown"}, ensure_ascii=False))
            failed += 1
            continue
        path = source_path(raw_dir, document)
        if not path.is_file():
            if args.pending:  # --pending chỉ xử lý phiên bản đã có file trên máy này
                continue
            print(json.dumps({"doc_id": doc_id, "status": "missing_file", "path": str(path)}))
            failed += 1
            continue
        try:
            result = pipeline.ingest(path, document, embed=args.embed)
        except SQLAlchemyError:
            raise
        except Exception as exc:  # Lỗi VLM/file/dữ liệu của một bản không dừng cả lô
            print(json.dumps({"doc_id": doc_id, "status": "failed", "error": str(exc)[:500]}))
            failed += 1
            continue
        print(
            json.dumps(
                {
                    "doc_id": doc_id,
                    "status": result.status,
                    "num_pages": result.num_pages,
                    "num_chunks": len(result.chunks),
                    "warnings": result.warnings,
                },
                ensure_ascii=False,
            )
        )
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except SQLAlchemyError:
        # Driver errors can contain credentials and source text; keep CLI output concise.
        print(
            "Database operation failed; check connectivity, migrations and server logs",
            file=sys.stderr,
        )
    except (ValueError, OSError, AppError) as exc:
        print(f"Ingestion failed: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
