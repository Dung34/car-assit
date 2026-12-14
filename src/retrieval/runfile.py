"""Chạy bộ câu hỏi eval qua một retriever và ghi run file cho Evaluation (contract mục 7.3)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from src.core.config import RetrievalConfig
from src.core.errors import RetrievalError
from src.domain.documents import Chunk
from src.domain.evaluation import EvalQuestion, RunHit, RunRecord
from src.domain.ports import Retriever
from src.retrieval.tokenize import BM25_TOKENIZER_VERSION

logger = logging.getLogger(__name__)


def load_chunks(path: Path) -> list[Chunk]:
    with path.open(encoding="utf-8") as f:
        return [Chunk.model_validate_json(line) for line in f if line.strip()]


def load_questions(path: Path) -> list[EvalQuestion]:
    with path.open(encoding="utf-8") as f:
        return [EvalQuestion.model_validate_json(line) for line in f if line.strip()]


@dataclass(frozen=True)
class Snapshot:
    snapshot_id: str
    chunks: list[Chunk]
    # doc_id → thông tin tài liệu trong snapshot.json (title, source_uri, ...); Generation dùng
    # cho citation. Rỗng nếu snapshot.json không có mục `documents`.
    documents: dict[str, dict] = field(default_factory=dict)


def load_snapshot(processed_dir: Path) -> Snapshot:
    """Đọc snapshot.json + chunks.jsonl do Ingestion export (data/processed/).

    Ingestion ghi chunks.jsonl trước, snapshot.json sau: đọc trúng lúc đang export thì mã băm
    lệch → ValueError, không chạy eval trên bộ chunk không khớp snapshot_id.
    """
    meta = json.loads((processed_dir / "snapshot.json").read_text(encoding="utf-8"))
    payload = (processed_dir / meta["chunks_file"]).read_bytes()
    if hashlib.sha256(payload).hexdigest() != meta["chunks_sha256"]:
        raise ValueError(
            f"{meta['chunks_file']} không khớp chunks_sha256 trong snapshot.json; export lại"
        )
    lines = payload.decode("utf-8").splitlines()
    chunks = [Chunk.model_validate_json(line) for line in lines if line.strip()]
    documents = {d["doc_id"]: d for d in meta.get("documents", [])}
    return Snapshot(snapshot_id=meta["snapshot_id"], chunks=chunks, documents=documents)


def retrieval_config_hash(config: RetrievalConfig, embedding_model: str) -> str:
    """8 hex đầu của sha256(JSON config retrieval + model embedding, sort keys).

    Đổi top_k, rrf_k, candidates, model embedding hoặc tokenizer BM25 → hash mới → run file mới,
    không ghi đè.
    """
    payload = {
        "top_k": config.top_k,
        "rrf_k": config.rrf_k,
        "candidates": config.candidates,
        "embedding_model": embedding_model,
        "bm25_tokenizer": BM25_TOKENIZER_VERSION,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:8]


@dataclass
class QueryRun:
    records: list[RunRecord] = field(default_factory=list)
    failed_qids: list[str] = field(default_factory=list)  # Câu bị RetrievalError, không có record


def run_queries(
    retriever: Retriever,
    questions: list[EvalQuestion],
    *,
    snapshot_id: str,
    config_hash: str,
    top_k: int,
) -> QueryRun:
    """Mỗi câu hỏi một RunRecord, cả câu `abstain` (Evaluation tự loại khi tính Recall/MRR).

    Câu nào lỗi (vd. API embed hết retry) thì ghi vào `failed_qids` và chạy tiếp câu sau,
    không ghi record `hits=[]` vì Evaluation sẽ tính đó là miss.
    """
    mismatched = sorted({q.snapshot_id for q in questions} - {snapshot_id})
    if mismatched:
        logger.warning("câu hỏi gán snapshot %s, khác snapshot chạy %s", mismatched, snapshot_id)

    run = QueryRun()
    for q in questions:
        start = time.perf_counter()
        try:
            results = retriever.search(q.question, top_k=top_k)
        except RetrievalError as e:
            logger.error("%s %s: %s", retriever.method, q.id, e)
            run.failed_qids.append(q.id)
            continue
        latency_ms = round((time.perf_counter() - start) * 1000)
        hits = [
            RunHit(
                rank=r.rank,
                chunk_id=r.chunk.chunk_id,
                doc_id=r.chunk.doc_id,
                score=r.score,
                evidence_units=sorted(r.chunk.evidence_units()),
            )
            for r in results
        ]
        run.records.append(
            RunRecord(
                qid=q.id,
                method=retriever.method,
                snapshot_id=snapshot_id,
                config_hash=config_hash,
                hits=hits,
                latency_ms=latency_ms,
            )
        )
    return run


def run_file_path(
    out_dir: Path, snapshot_id: str, method: str, config_hash: str, *, partial: bool = False
) -> Path:
    """`partial=True`: run thiếu câu do lỗi, đuôi `.partial.jsonl` để không bị lấy nhầm."""
    suffix = ".partial.jsonl" if partial else ".jsonl"
    return out_dir / f"{snapshot_id}__{method}__{config_hash}{suffix}"


def write_run_file(records: list[RunRecord], path: Path) -> Path:
    """Ghi file tạm rồi đổi tên, để Evaluation không đọc phải file ghi dở."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(record.model_dump_json() + "\n")
    os.replace(tmp, path)
    return path
