"""CLI: xem tokenizer tách text thế nào, và chunk nào khớp nhất với một query.

Chạy từ thư mục gốc repo:
    python -m scripts.inspect_tokens "Đèn cảnh báo áp suất LỐP"
    python -m scripts.inspect_tokens --chunks tests/fixtures/retrieval/chunks.jsonl
    python -m scripts.inspect_tokens --chunks tests/fixtures/retrieval/chunks.jsonl \
        --query "Pin cao áp được bảo hành bao lâu?" --top 5
    python -m scripts.inspect_tokens --chunks tests/fixtures/retrieval/chunks.jsonl \
        --query "Pin cao áp được bảo hành bao lâu?" --method bm25

--method overlap (mặc định): đếm số token trùng, chỉ cần thư viện chuẩn.
--method bm25: kết quả của BM25Retriever (rank, điểm, IDF từng token); cần rank-bm25 + pydantic.
    Thêm --doc-ids fx-vf6-warranty-vi để chỉ tìm trong các tài liệu đó.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.retrieval.tokenize import tokenize


def _load_chunks(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _print_overlap(chunks: list[dict], query_text: str, top: int) -> None:
    query = set(tokenize(query_text))
    print(f"query tokens: {sorted(query)}\n")
    scored = sorted(
        ((sorted(query & set(tokenize(c["text"]))), c) for c in chunks),
        key=lambda x: (-len(x[0]), x[1]["chunk_id"]),
    )
    for rank, (matched, c) in enumerate(scored[:top], start=1):
        print(f"{rank}. [{len(matched)}] {c['chunk_id']}\n   khớp: {matched}\n   {c['text']}")


def _print_bm25(
    chunks: list[dict], query_text: str, top: int, doc_ids: list[str] | None
) -> None:
    # Import muộn để chế độ overlap vẫn chạy khi chưa cài rank-bm25/pydantic
    from src.domain.documents import Chunk, SearchFilter
    from src.indexing.bm25 import BM25Index
    from src.retrieval.bm25 import BM25Retriever

    index = BM25Index()
    index.rebuild(Chunk.model_validate(c) for c in chunks)
    filters = SearchFilter(doc_ids=doc_ids) if doc_ids is not None else None
    results = BM25Retriever(index).search(query_text, top_k=top, filters=filters)

    query = tokenize(query_text)
    print("query tokens (IDF):", {t: round(index.idf(t), 3) for t in dict.fromkeys(query)})
    print(f"corpus: {len(index)} chunk, filter doc_ids: {doc_ids}, kết quả: {len(results)}\n")

    for r in results:
        c = r.chunk
        tokens = set(tokenize(c.text))
        matched = {t: round(index.idf(t), 3) for t in dict.fromkeys(query) if t in tokens}
        print(f"{r.rank}. {r.score:7.3f}  {c.chunk_id}\n   khớp (IDF): {matched}\n   {c.text}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("text", nargs="?", help="Text cần tách token")
    parser.add_argument("--chunks", type=Path, help="File chunks.jsonl")
    parser.add_argument("--query", help="Query để xếp hạng chunk")
    parser.add_argument("--method", choices=["overlap", "bm25"], default="overlap")
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument(
        "--doc-ids", nargs="*", help="Chỉ tìm trong các doc_id này (chỉ dùng với --method bm25)"
    )
    args = parser.parse_args()

    if args.text:
        print(tokenize(args.text))

    if args.chunks is None:
        if not args.text:
            parser.print_help()
        return

    chunks = _load_chunks(args.chunks)
    if args.query is None:
        for c in chunks:
            print(f"{c['chunk_id']}\n  {tokenize(c['text'])}")
        return

    if args.method == "bm25":
        _print_bm25(chunks, args.query, args.top, args.doc_ids)
    else:
        _print_overlap(chunks, args.query, args.top)


if __name__ == "__main__":
    main()
