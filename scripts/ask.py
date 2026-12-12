"""CLI: hỏi nhanh một câu qua retrieval, in top_k chunk. Dùng để kiểm tra sau khi tạo dữ liệu.

Chạy từ thư mục gốc repo sau scripts.ingest + scripts.build_index:
    python -m scripts.ask "Áp suất lốp trước và sau bao nhiêu kPa?"
    python -m scripts.ask "..." --method bm25          # Không cần DB/API key
    python -m scripts.ask "..." --answer               # Thêm câu trả lời có citation (cần LLM_*)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml
from sqlalchemy.exc import SQLAlchemyError

from src.core.config import get_settings, load_generation_config
from src.core.errors import LLMError, RetrievalError
from src.generation.answer import answer_question
from src.generation.llm.openai_compat import make_llm
from src.generation.prompts import format_pages, load_prompt
from src.retrieval.factory import load_retrievers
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
    parser.add_argument("--vector-store", choices=["file", "pg"], default="pg")
    parser.add_argument("--snapshot-dir", type=Path, default=settings.data_dir / "processed")
    parser.add_argument("--answer", action="store_true", help="Sinh câu trả lời có citation")
    args = parser.parse_args(argv)

    if args.answer:
        # Kiểm tra cấu hình LLM trước retrieval để không tốn lượt embed khi thiếu key
        try:
            gen_config = load_generation_config(settings.config_path)
            prompt_version, template = load_prompt(gen_config.prompt)
            llm = make_llm(settings)
        except (LLMError, OSError, ValueError, yaml.YAMLError) as e:
            # ValueError gồm pydantic ValidationError của mục `generation`
            print(f"{e}", file=sys.stderr)
            return 1

    try:
        snapshot = load_snapshot(args.snapshot_dir)
    except (OSError, KeyError, ValueError) as e:
        print(f"không đọc được snapshot: {e}; chạy scripts.ingest trước", file=sys.stderr)
        return 1
    try:
        with load_retrievers(
            settings, snapshot=snapshot, methods=[args.method], vector_store=args.vector_store
        ) as retrievers:
            top_k = args.top_k or retrievers.config.top_k
            results = retrievers[args.method].search(args.question, top_k=top_k)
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

    if not args.answer:
        return 0
    try:
        answer = answer_question(
            args.question,
            results,
            llm=llm,
            template=template,
            prompt_version=prompt_version,
            documents=snapshot.documents,
            max_context_chunks=gen_config.max_context_chunks,
        )
    except LLMError as e:
        print(f"{e}", file=sys.stderr)
        return 1
    print(
        f"\n--- {answer.behavior} · {answer.llm_model} · {answer.prompt_version}"
        f" · {answer.latency_ms} ms\n{answer.answer}"
    )
    for cit in answer.citations:
        where = _where(cit.page_start, cit.page_end, cit.section_path)
        quote = " ".join(cit.quote.split())[:120]
        print(f"[{cit.marker}] {cit.doc_id} · {where}: {quote}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
