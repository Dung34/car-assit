"""CLI: hỏi nhanh một câu qua retrieval, in top_k chunk. Dùng để kiểm tra sau khi tạo dữ liệu.

Chạy từ thư mục gốc repo sau scripts.ingest + scripts.build_index:
    python -m scripts.ask "Áp suất lốp trước và sau bao nhiêu kPa?"
    python -m scripts.ask "..." --method bm25          # Không cần DB/API key
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from src.core.config import get_settings
from src.core.errors import RetrievalError
from src.generation.prompts import format_pages
from src.retrieval.factory import load_retrievers
from src.retrieval.rerank import answer_retriever
from src.retrieval.runfile import load_snapshot


def _where(page_start: int | None, page_end: int | None, section_path: list[str]) -> str:
    if page_start is None:
        return " > ".join(section_path)
    return format_pages(page_start, page_end)


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("question")
    parser.add_argument("--method", choices=["bm25", "dense", "hybrid_rrf"], default="hybrid_rrf")
    parser.add_argument("--top-k", type=int, help="Mặc định theo config")
    parser.add_argument("--snapshot-dir", type=Path, default=settings.data_dir / "processed")
    args = parser.parse_args(argv)

    try:
        snapshot = load_snapshot(args.snapshot_dir)
    except (OSError, KeyError, ValueError) as e:
        print(f"không đọc được snapshot: {e}; chạy scripts.ingest trước", file=sys.stderr)
        return 1
    try:
        with load_retrievers(settings, snapshot=snapshot, methods=[args.method]) as retrievers:
            top_k = args.top_k or retrievers.config.top_k
            retriever = answer_retriever(settings, retrievers.config)(retrievers[args.method])
            results = retriever.search(args.question, top_k=top_k)
    except RetrievalError as e:
        print(f"{e}", file=sys.stderr)
        return 1
    except SQLAlchemyError:
        # Lỗi driver có thể chứa credentials; chỉ in thông báo ngắn như scripts.ingest
        print("Thao tác DB lỗi; kiểm tra kết nối và đã chạy alembic upgrade head", file=sys.stderr)
        return 1

    print(f"{snapshot.snapshot_id} · {args.method} · {len(results)} kết quả")
    for r in results:
        c = r.chunk
        where = _where(c.page_start, c.page_end, c.section_path)
        snippet = " ".join(c.text.split())[:200]
        print(f"\n{r.rank}. [{r.score:.4f}] {c.doc_id} · {where}\n   {snippet}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
