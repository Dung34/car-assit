import json
import logging
from pathlib import Path

import pytest

from scripts.ask import main as ask_main
from scripts.run_retrieval import main as run_retrieval_main
from src.core.config import RetrievalConfig, get_settings, load_retrieval_config
from src.core.errors import RetrievalError
from src.domain.evaluation import RunRecord
from src.indexing.bm25 import BM25Index
from src.retrieval.bm25 import BM25Retriever
from src.retrieval.runfile import (
    load_chunks,
    load_questions,
    load_snapshot,
    retrieval_config_hash,
    run_file_path,
    run_queries,
    write_run_file,
)
from tests.unit.fakes import FakeEmbedder, write_snapshot

APP = Path(__file__).parents[2]
CONTRACT = APP / "tests" / "fixtures" / "contract"
SNAPSHOT = "snap-fixture-0001"


@pytest.fixture
def retriever() -> BM25Retriever:
    index = BM25Index()
    index.rebuild(load_chunks(CONTRACT / "chunks.jsonl"))
    return BM25Retriever(index)


@pytest.fixture
def questions():
    return load_questions(CONTRACT / "eval_questions.jsonl")


def test_load_base_yaml():
    config = load_retrieval_config(APP / "configs" / "base.yaml")
    assert config == RetrievalConfig(top_k=5, methods=["bm25", "dense", "hybrid_rrf"], rrf_k=60)
    assert config.candidates == 50


def test_unknown_retrieval_key_rejected(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("retrieval:\n  top_k: 5\n  rrf: 60\n", encoding="utf-8")
    with pytest.raises(ValueError, match="rrf"):
        load_retrieval_config(path)


def test_config_hash_is_stable_and_sensitive():
    base = RetrievalConfig()
    h = retrieval_config_hash(base, "openai/text-embedding-3-small")
    assert len(h) == 8 and int(h, 16) >= 0
    assert h == retrieval_config_hash(RetrievalConfig(), "openai/text-embedding-3-small")
    assert h != retrieval_config_hash(RetrievalConfig(rrf_k=30), "openai/text-embedding-3-small")
    assert h != retrieval_config_hash(base, "other/model")


def test_run_queries_one_record_per_question(retriever, questions):
    run = run_queries(retriever, questions, snapshot_id=SNAPSHOT, config_hash="a1b2c3d4", top_k=5)
    records = run.records
    assert run.failed_qids == []
    assert [r.qid for r in records] == [q.id for q in questions]
    assert all(r.method == "bm25" and r.snapshot_id == SNAPSHOT for r in records)
    assert all(r.latency_ms >= 0 and len(r.hits) <= 5 for r in records)


def test_hits_carry_evidence_units(retriever, questions):
    record = run_queries(
        retriever, questions[:1], snapshot_id=SNAPSHOT, config_hash="a1b2c3d4", top_k=5
    ).records[0]
    top = record.hits[0]
    assert top.rank == 1
    assert top.chunk_id.startswith(top.doc_id + "#")
    # Câu hỏi đèn áp suất lốp → evidence là trang 42 của manual
    assert "fx-vf8-2024-manual-vi@p42" in top.evidence_units


def test_snapshot_mismatch_logs_warning(retriever, questions, caplog):
    with caplog.at_level(logging.WARNING):
        run_queries(retriever, questions, snapshot_id="snap-khac", config_hash="x", top_k=5)
    assert "snap-fixture-0001" in caplog.text


def test_write_run_file_roundtrip(retriever, questions, tmp_path):
    records = run_queries(
        retriever, questions, snapshot_id=SNAPSHOT, config_hash="a1b2c3d4", top_k=5
    ).records
    path = run_file_path(tmp_path / "runs", SNAPSHOT, "bm25", "a1b2c3d4")
    assert path.name == "snap-fixture-0001__bm25__a1b2c3d4.jsonl"
    write_run_file(records, path)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [RunRecord.model_validate_json(line) for line in lines] == records
    assert not path.with_suffix(".tmp").exists()


class FlakyRetriever:
    """Raise RetrievalError ở câu thứ `fail_at` (đếm từ 0), các câu khác chuyển xuống BM25."""

    def __init__(self, inner, fail_at: int) -> None:
        self._inner = inner
        self._fail_at = fail_at
        self._n = 0
        self.method = inner.method

    def search(self, query, top_k=5, filters=None):
        n, self._n = self._n, self._n + 1
        if n == self._fail_at:
            raise RetrievalError("429 hết retry")
        return self._inner.search(query, top_k=top_k, filters=filters)


def test_failed_question_skipped_and_reported(retriever, questions, caplog):
    with caplog.at_level(logging.ERROR):
        run = run_queries(
            FlakyRetriever(retriever, fail_at=1),
            questions,
            snapshot_id=SNAPSHOT,
            config_hash="a1b2c3d4",
            top_k=5,
        )
    assert run.failed_qids == [questions[1].id]
    assert [r.qid for r in run.records] == [questions[0].id, *[q.id for q in questions[2:]]]
    assert questions[1].id in caplog.text


def test_partial_run_file_path(tmp_path):
    path = run_file_path(tmp_path, SNAPSHOT, "dense", "a1b2c3d4", partial=True)
    assert path.name == "snap-fixture-0001__dense__a1b2c3d4.partial.jsonl"


def test_cli_bm25_without_api_key(tmp_path, capsys):
    code = run_retrieval_main(
        [
            "--chunks", str(CONTRACT / "chunks.jsonl"),
            "--questions", str(CONTRACT / "eval_questions.jsonl"),
            "--snapshot-id", SNAPSHOT,
            "--methods", "bm25",
            "--config", str(APP / "configs" / "base.yaml"),
            "--out-dir", str(tmp_path),
        ]
    )  # fmt: skip
    assert code == 0
    files = list(tmp_path.glob(f"{SNAPSHOT}__bm25__*.jsonl"))
    assert len(files) == 1
    rows = [json.loads(line) for line in files[0].read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3
    assert "bm25: 3 câu" in capsys.readouterr().out


def test_load_snapshot_reads_id_and_chunks(tmp_path):
    payload = (CONTRACT / "chunks.jsonl").read_bytes()
    snapshot = load_snapshot(write_snapshot(tmp_path / "processed", payload))
    assert snapshot.snapshot_id == SNAPSHOT
    assert snapshot.chunks == load_chunks(CONTRACT / "chunks.jsonl")
    assert snapshot.documents == {}


def test_load_snapshot_reads_documents_by_id(tmp_path):
    directory = write_snapshot(tmp_path / "processed", (CONTRACT / "chunks.jsonl").read_bytes())
    meta = json.loads((directory / "snapshot.json").read_text(encoding="utf-8"))
    meta["documents"] = [
        {"doc_id": "fx-vf8-2024-manual-vi", "title": "Sách VF 8", "source_uri": "upload://a.pdf"}
    ]
    (directory / "snapshot.json").write_text(json.dumps(meta), encoding="utf-8")
    documents = load_snapshot(directory).documents
    assert documents["fx-vf8-2024-manual-vi"]["title"] == "Sách VF 8"


def test_load_snapshot_rejects_chunks_changed_after_export(tmp_path):
    directory = write_snapshot(tmp_path / "processed", (CONTRACT / "chunks.jsonl").read_bytes())
    # Mô phỏng export mới đã ghi chunks.jsonl nhưng chưa kịp ghi snapshot.json
    with (directory / "chunks.jsonl").open("ab") as f:
        f.write(b"\n")
    with pytest.raises(ValueError, match="chunks_sha256"):
        load_snapshot(directory)


def test_cli_reads_snapshot_dir(tmp_path, capsys):
    directory = write_snapshot(tmp_path / "processed", (CONTRACT / "chunks.jsonl").read_bytes())
    code = run_retrieval_main(
        [
            "--snapshot-dir", str(directory),
            "--questions", str(CONTRACT / "eval_questions.jsonl"),
            "--methods", "bm25",
            "--config", str(APP / "configs" / "base.yaml"),
            "--out-dir", str(tmp_path / "runs"),
        ]
    )  # fmt: skip
    assert code == 0
    assert len(list((tmp_path / "runs").glob(f"{SNAPSHOT}__bm25__*.jsonl"))) == 1


def test_cli_missing_snapshot_returns_error(tmp_path, capsys):
    code = run_retrieval_main(
        [
            "--snapshot-dir", str(tmp_path / "missing"),
            "--questions", str(CONTRACT / "eval_questions.jsonl"),
            "--methods", "bm25",
            "--out-dir", str(tmp_path / "runs"),
        ]
    )  # fmt: skip
    assert code == 1
    assert "snapshot.json" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_cli_chunks_requires_snapshot_id(tmp_path):
    with pytest.raises(SystemExit) as exc:
        run_retrieval_main(
            [
                "--chunks", str(CONTRACT / "chunks.jsonl"),
                "--questions", str(CONTRACT / "eval_questions.jsonl"),
            ]
        )  # fmt: skip
    assert exc.value.code == 2


def test_cli_pg_store_requires_database_url(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setattr(
        "src.retrieval.factory.make_embedder", lambda settings: FakeEmbedder(dim=1536)
    )
    get_settings.cache_clear()
    try:
        code = run_retrieval_main(
            [
                "--chunks", str(CONTRACT / "chunks.jsonl"),
                "--snapshot-id", SNAPSHOT,
                "--questions", str(CONTRACT / "eval_questions.jsonl"),
                "--methods", "dense",
                "--vector-store", "pg",
                "--out-dir", str(tmp_path / "runs"),
            ]
        )  # fmt: skip
    finally:
        get_settings.cache_clear()
    assert code == 1
    assert "DATABASE_URL" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_ask_bm25_prints_ranked_chunks(tmp_path, capsys):
    directory = write_snapshot(tmp_path / "processed", (CONTRACT / "chunks.jsonl").read_bytes())
    question = "Đèn cảnh báo áp suất lốp màu vàng"
    assert ask_main([question, "--method", "bm25", "--snapshot-dir", str(directory)]) == 0
    out = capsys.readouterr().out
    assert f"{SNAPSHOT} · bm25" in out
    assert "1. [" in out and "fx-vf8-2024-manual-vi · trang 42" in out


def test_ask_without_snapshot_returns_error(tmp_path, capsys):
    assert ask_main(["câu hỏi", "--method", "bm25", "--snapshot-dir", str(tmp_path)]) == 1
    assert "chạy scripts.ingest trước" in capsys.readouterr().err


@pytest.mark.parametrize("config", ["generation:\n  max_context_chunks: 0\n", "generation: [\n"])
def test_ask_answer_with_bad_generation_config_returns_error(tmp_path, monkeypatch, capsys, config):
    path = tmp_path / "base.yaml"
    path.write_text(config, encoding="utf-8")
    monkeypatch.setenv("CONFIG_PATH", str(path))
    get_settings.cache_clear()
    try:
        code = ask_main(
            ["câu hỏi", "--method", "bm25", "--answer", "--snapshot-dir", str(tmp_path)]
        )
    finally:
        get_settings.cache_clear()
    assert code == 1
    err = capsys.readouterr().err
    assert err and "snapshot" not in err  # Dừng ở bước kiểm tra config, trước retrieval
