"""CLI: embed chunk của snapshot vào pgvector (bảng chunk_embeddings). Chạy sau scripts.ingest.

Đọc snapshot Ingestion export (mặc định data/processed/), embed chunk chưa có vector của
EMBEDDING_MODEL; chạy lại không gọi API. Retrieval dense chỉ đọc vector, không tự embed, nên thứ
tự bắt buộc là ingest → build_index → ask / run_retrieval. BM25 không cần build trước: index nằm
trong RAM, dựng lại từ snapshot mỗi lần retrieval chạy.

Chạy từ thư mục gốc repo (cần DATABASE_URL và OPENROUTER_API_KEY trong .env):
    python -m scripts.build_index
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from src.core.config import get_settings
from src.core.errors import RetrievalError
from src.retrieval.embedder import make_embedder
from src.retrieval.indexer import VectorIndexer
from src.retrieval.runfile import load_snapshot
from src.storage.db import make_engine, make_session_factory
from src.storage.vector_store import PgVectorStore


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--snapshot-dir", type=Path, default=settings.data_dir / "processed")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if not settings.database_url:
        print("cần DATABASE_URL trong .env", file=sys.stderr)
        return 1
    try:
        snapshot = load_snapshot(args.snapshot_dir)
    except (OSError, KeyError, ValueError) as e:
        print(f"không đọc được snapshot: {e}; chạy scripts.ingest trước", file=sys.stderr)
        return 1

    engine = make_engine(settings.database_url)
    try:
        sessions = make_session_factory(engine)
        store = PgVectorStore(sessions)
        embedder = make_embedder(settings)
        VectorIndexer(embedder, store).index(snapshot.chunks)  # Lỗi thì raise, không ghi một phần
        n = len(snapshot.chunks)
        print(f"{snapshot.snapshot_id}: {n}/{n} chunk có vector")
    except RetrievalError as e:
        print(f"{e}", file=sys.stderr)
        return 1
    except SQLAlchemyError:
        # Lỗi driver có thể chứa credentials; chỉ in thông báo ngắn như scripts.ingest
        print("Thao tác DB lỗi; kiểm tra kết nối và đã chạy alembic upgrade head", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
