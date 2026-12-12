"""Smoke test Phase 0 (không cần DB): snapshot fixture → load_retrievers(bm25) → search.

Lưới an toàn cho refactor (docs/REFACTOR-ROADMAP.md): chạy `pytest tests -q -m smoke`.
"""

import pytest

from src.core.config import RetrievalConfig, Settings
from src.retrieval.factory import load_retrievers
from src.retrieval.runfile import load_snapshot
from tests.unit.fakes import FIXTURE, write_snapshot

pytestmark = pytest.mark.smoke


def test_smoke_snapshot_to_bm25_top_hit(tmp_path):
    snapshot = load_snapshot(write_snapshot(tmp_path, FIXTURE.read_bytes()))
    retrievers = load_retrievers(
        Settings(_env_file=None), config=RetrievalConfig(), snapshot=snapshot, methods=["bm25"]
    )
    hits = retrievers["bm25"].search("đèn báo áp suất lốp TPMS", top_k=3)
    assert hits and hits[0].chunk.chunk_id == "fx-vf6-2025-manual-vi#a1b2c3d4#00001", hits
