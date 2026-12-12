import pytest

from scripts.run_eval import score_run
from src.domain.evaluation import EvalQuestion, RunRecord


def inputs():
    question = EvalQuestion(
        id="q-manual-001",
        question="Synthetic",
        task_group="manual",
        snapshot_id="snap-test",
        expected_behavior="answer",
        split="dev",
        labeler="fixture",
        reviewer="fixture",
        evidence=[{"doc_id": "fx-manual-vi", "page": 1}, {"doc_id": "fx-manual-vi", "page": 2}],
    )
    record = RunRecord(
        qid=question.id,
        method="bm25",
        snapshot_id="snap-test",
        config_hash="test",
        latency_ms=1,
        hits=[
            {
                "rank": i,
                "chunk_id": f"c{i}",
                "doc_id": "fx-manual-vi",
                "score": 1.0,
                "evidence_units": [f"fx-manual-vi@p{page}"],
            }
            for i, page in enumerate([3, 1, 1, 4, 5, 2], start=1)
        ],
    )
    return question, record


def test_top_five_unit_dedup_and_behavior_exclusion():
    q, r = inputs()
    behavior = q.model_copy(
        update={"id": "q-manual-002", "expected_behavior": "clarify", "evidence": []}
    )
    result = score_run([q, behavior], [r, r.model_copy(update={"qid": behavior.id})])
    assert result["overall"]["recall_at_5"] == 0.5
    assert result["overall"]["mrr_at_5"] == 0.5
    assert result["overall"]["count"] == 1
    assert result["excluded_behavior_qids"] == [behavior.id]


def test_reject_incomplete_duplicate_and_mismatched_runs():
    q, r = inputs()
    for records in ([], [r, r], [r.model_copy(update={"snapshot_id": "wrong"})]):
        with pytest.raises(ValueError):
            score_run([q], records)
