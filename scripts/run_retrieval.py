"""CLI: chạy bộ câu hỏi eval qua bm25 / dense / hybrid_rrf, ghi mỗi method một run file.

Chạy từ thư mục gốc repo (dense và hybrid_rrf cần OPENROUTER_API_KEY trong .env). Mặc định đọc
snapshot Ingestion export ở data/processed/ (snapshot_id lấy từ snapshot.json):
    python -m scripts.run_retrieval --questions evals/datasets/<snapshot_id>.jsonl

    # Chỉ BM25, không cần API key:
    python -m scripts.run_retrieval --questions ... --methods bm25

    # Dense đọc vector từ pgvector (cần DATABASE_URL) thay cho file .npz:
    python -m scripts.run_retrieval --questions ... --vector-store pg

    # File chunk không kèm snapshot.json (vd. fixture):
    python -m scripts.run_retrieval --chunks <file>.jsonl --snapshot-id <id> --questions ...
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from src.core.config import get_settings, load_retrieval_config
from src.core.errors import RetrievalError
from src.domain.evaluation import EvalQuestion
from src.domain.ports import Retriever
from src.retrieval.factory import load_retrievers
from src.retrieval.runfile import (
    Snapshot,
    load_chunks,
    load_questions,
    load_snapshot,
    retrieval_config_hash,
    run_file_path,
    run_queries,
    write_run_file,
)

DEFAULT_OUT_DIR = Path("evals/results/runs")


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--questions", type=Path, required=True, help="Dataset EvalQuestion")
    parser.add_argument(
        "--snapshot-dir",
        type=Path,
        default=settings.data_dir / "processed",
        help="Thư mục chứa snapshot.json + chunks.jsonl do scripts.ingest export",
    )
    parser.add_argument("--chunks", type=Path, help="File chunks.jsonl, thay cho --snapshot-dir")
    parser.add_argument("--snapshot-id", help="Bắt buộc khi dùng --chunks")
    parser.add_argument(
        "--methods", nargs="+", choices=["bm25", "dense", "hybrid_rrf"], help="Mặc định theo config"
    )
    parser.add_argument("--config", type=Path, default=settings.config_path)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument(
        "--vector-store",
        choices=["file", "pg"],
        default="file",
        help="Nơi lưu vector cho dense: file .npz (offline) hoặc bảng chunk_embeddings",
    )
    parser.add_argument(
        "--embeddings-cache",
        type=Path,
        default=settings.data_dir / "indexes" / "embeddings.npz",
        help="File .npz lưu embedding (--vector-store file); chạy lại không gọi API cho chunk cũ",
    )
    args = parser.parse_args(argv)
    if bool(args.chunks) != bool(args.snapshot_id):
        parser.error("--chunks và --snapshot-id phải dùng cùng nhau")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    config = load_retrieval_config(args.config)
    methods = args.methods or config.methods
    try:
        if args.chunks:
            snapshot = Snapshot(snapshot_id=args.snapshot_id, chunks=load_chunks(args.chunks))
        else:
            snapshot = load_snapshot(args.snapshot_dir)
    except (OSError, KeyError, ValueError) as e:
        print(f"không đọc được chunk: {e}", file=sys.stderr)
        return 1
    questions = load_questions(args.questions)
    config_hash = retrieval_config_hash(config, settings.embedding_model)
    print(
        f"{snapshot.snapshot_id}: {len(snapshot.chunks)} chunk, {len(questions)} câu, "
        f"config_hash={config_hash}"
    )

    try:
        with load_retrievers(
            settings,
            config=config,
            snapshot=snapshot,
            methods=methods,
            vector_store=args.vector_store,
            embeddings_cache=args.embeddings_cache,
        ) as retrievers:
            return _write_runs(
                retrievers.by_method,
                methods,
                questions,
                args.out_dir,
                snapshot.snapshot_id,
                config_hash,
                config.top_k,
            )
    except RetrievalError as e:
        print(f"{e}", file=sys.stderr)
        return 1
    except SQLAlchemyError:
        # Lỗi driver có thể chứa credentials; chỉ in thông báo ngắn như scripts.ingest
        print("Thao tác DB lỗi; kiểm tra kết nối và đã chạy alembic upgrade head", file=sys.stderr)
        return 1


def _write_runs(
    retrievers: dict[str, Retriever],
    methods: list[str],
    questions: list[EvalQuestion],
    out_dir: Path,
    snapshot_id: str,
    config_hash: str,
    top_k: int,
) -> int:
    exit_code = 0
    for method in methods:
        run = run_queries(
            retrievers[method],
            questions,
            snapshot_id=snapshot_id,
            config_hash=config_hash,
            top_k=top_k,
        )
        partial = bool(run.failed_qids)
        path = run_file_path(out_dir, snapshot_id, method, config_hash, partial=partial)
        write_run_file(run.records, path)
        print(f"{method}: {len(run.records)} câu → {path}")
        if partial:
            exit_code = 1
            print(f"{method}: {len(run.failed_qids)} câu lỗi: {run.failed_qids}", file=sys.stderr)
        else:
            # Lần chạy đủ câu thay cho file partial cũ (nếu có) của cùng config
            stale = run_file_path(out_dir, snapshot_id, method, config_hash, partial=True)
            stale.unlink(missing_ok=True)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
