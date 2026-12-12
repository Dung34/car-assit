"""Score complete retrieval runs against reviewed source evidence (no API calls)."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from src.domain.evaluation import EvalQuestion, RunRecord


def read_jsonl(path: Path, model):
    if ".partial" in path.name:
        raise ValueError(f"Không chấm file partial: {path}")
    return [
        model.model_validate_json(line) for line in path.read_text().splitlines() if line.strip()
    ]


def score_run(questions: list[EvalQuestion], records: list[RunRecord]) -> dict:
    expected = {q.id for q in questions}
    if not questions or len(expected) != len(questions):
        raise ValueError("Dataset rỗng hoặc trùng ID")
    if len({q.snapshot_id for q in questions}) != 1:
        raise ValueError("Dataset phải có một snapshot")
    if len(records) != len(expected) or {r.qid for r in records} != expected:
        raise ValueError("Run thiếu/thừa câu hoặc trùng qid")
    signatures = {(r.method, r.snapshot_id, r.config_hash) for r in records}
    if len(signatures) != 1:
        raise ValueError("Run trộn method/snapshot/config")
    method, snapshot, config = next(iter(signatures))
    if snapshot != questions[0].snapshot_id:
        raise ValueError("Snapshot dataset và run không khớp")
    lookup = {r.qid: r for r in records}
    details = []
    excluded = []
    for q in questions:
        record = lookup[q.id]
        hits = sorted(record.hits, key=lambda h: h.rank)
        if [h.rank for h in hits] != list(range(1, len(hits) + 1)):
            raise ValueError(f"{q.id}: rank phải liên tục từ 1")
        if len({h.chunk_id for h in hits}) != len(hits):
            raise ValueError(f"{q.id}: chunk_id trùng")
        if q.expected_behavior != "answer":
            excluded.append(q.id)
            continue
        relevant = {e.unit() for e in q.evidence}
        if not relevant:
            raise ValueError(f"{q.id}: answer thiếu evidence")
        top = hits[:5]
        retrieved = {unit for h in top for unit in h.evidence_units}
        found = relevant & retrieved
        rank = next((h.rank for h in top if relevant.intersection(h.evidence_units)), None)
        details.append(
            {
                "qid": q.id,
                "task_group": q.task_group,
                "recall_at_5": len(found) / len(relevant),
                "rr_at_5": 1 / rank if rank else 0.0,
                "first_relevant_rank": rank,
                "relevant_units": sorted(relevant),
                "found_units": sorted(found),
                "missing_units": sorted(relevant - found),
                "all_evidence_found": found == relevant,
                "latency_ms": record.latency_ms,
            }
        )
    if not details:
        raise ValueError("Không có câu answer để tính metric")

    def aggregate(rows):
        return {
            "count": len(rows),
            "recall_at_5": statistics.mean(r["recall_at_5"] for r in rows),
            "mrr_at_5": statistics.mean(r["rr_at_5"] for r in rows),
            "all_evidence_found_count": sum(r["all_evidence_found"] for r in rows),
            "mean_latency_ms": statistics.mean(r["latency_ms"] for r in rows),
        }

    return {
        "method": method,
        "snapshot_id": snapshot,
        "config_hash": config,
        "total_run_records": len(records),
        "excluded_behavior_qids": excluded,
        "overall": aggregate(details),
        "by_task_group": {
            group: aggregate([r for r in details if r["task_group"] == group])
            for group in sorted({r["task_group"] for r in details})
        },
        "per_question": details,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, required=True)
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    parser.add_argument("--out-dir", type=Path, default=Path("evals/results"))
    args = parser.parse_args()
    try:
        questions = read_jsonl(args.questions, EvalQuestion)
        results = [score_run(questions, read_jsonl(p, RunRecord)) for p in args.runs]
        if len({r["method"] for r in results}) != len(results):
            raise ValueError("Chỉ nhận một run mỗi method trong một báo cáo")
        if len({r["config_hash"] for r in results}) != 1:
            raise ValueError("Các run phải có cùng config_hash để so sánh")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Không thể chấm: {exc}\n")
    repo = Path(__file__).resolve().parents[3]
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=repo, text=True))

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    report = {
        "evaluated_at": datetime.now(UTC).isoformat(),
        "evaluation_commit": commit,
        "working_tree_dirty": dirty,
        "retrieval_run_commit": None,
        "provenance_note": (
            "RunRecord không lưu commit/model của lúc chạy; "
            "không suy ra từ HEAD hiện tại."
        ),
        "dataset": str(args.questions),
        "dataset_sha256": digest(args.questions),
        "split_counts": dict(Counter(q.split for q in questions)),
        "dedup_policy": "Reject duplicate chunk IDs; count each evidence unit once.",
        "runs": [
            {"path": str(p), "sha256": digest(p), **r}
            for p, r in zip(args.runs, results, strict=True)
        ],
    }
    stem = f"{questions[0].snapshot_id}__{results[0]['config_hash']}__retrieval-eval"
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / f"{stem}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    lines = [
        "# Retrieval evaluation — Theon",
        "",
        f"Snapshot: `{questions[0].snapshot_id}`. Config hash: `{results[0]['config_hash']}`.",
        "",
        "Bộ dev; báo cáo này chỉ chấm retrieval, không chấm generation, citation hay behavior.",
        "",
        "| Method | Số câu | Recall@5 | MRR@5 | Đủ evidence | Latency TB (ms) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        a = r["overall"]
        lines.append(
            f"| {r['method']} | {a['count']} | {a['recall_at_5']:.4f} | "
            f"{a['mrr_at_5']:.4f} | {a['all_evidence_found_count']} | "
            f"{a['mean_latency_ms']:.2f} |"
        )
    lines += [
        "",
        "Câu abstain/clarify được loại khỏi metric retrieval. "
        "Latency trên câu được chấm, theo run file; không phải benchmark kiểm soát cache/mạng.",
        "",
        "## Câu thiếu bằng chứng trong top 5",
        "",
    ]
    for r in results:
        lines += [f"### {r['method']}", ""]
        misses = [d for d in r["per_question"] if d["missing_units"]]
        lines += [
            f"- `{d['qid']}`: Recall@5={d['recall_at_5']:.4f}; "
            f"thiếu {', '.join(d['missing_units'])}."
            for d in misses
        ] or ["Không có."]
        lines.append("")
    lines += [
        "## Giới hạn và provenance",
        "",
        "q-manual-013 và q-manual-016 gần trùng nội dung; "
        "xem thêm điểm theo task_group trong JSON. "
        "Page-level match chưa chứng minh chunk chứa đúng đoạn hỗ trợ đáp án.",
        "",
        f"Commit lúc chấm: `{commit}`; working tree dirty: `{dirty}`. "
        "Commit/model lúc tạo run chưa được ghi trong RunRecord. "
        "File JSON kèm SHA-256 dataset/run và điểm từng câu.",
        "",
    ]
    (args.out_dir / f"{stem}.md").write_text("\n".join(lines))
    print("\n".join(lines[:11]))
    print(f"Reports: {args.out_dir / stem} (.json/.md)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
