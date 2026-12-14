"""LiveRetrievers nạp đúng snapshot request yêu cầu và nạp lại khi snapshot đổi."""

from src.core.config import Settings
from src.domain.documents import Document
from src.retrieval import live as live_module
from src.retrieval.factory import Retrievers
from src.retrieval.live import LiveRetrievers
from tests.unit.fakes import load_chunks


class Snapshots:
    def __init__(self, active):
        self.active, self.read = active, []

    def active_id(self):
        return self.active

    def contents(self, snapshot_id):
        self.read.append(snapshot_id)
        chunks = load_chunks()[:3]
        doc = Document.model_validate(
            {
                "doc_id": chunks[0].doc_id,
                "title": "t",
                "source_uri": "upload://t",
                "format": "pdf",
                "doc_type": chunks[0].doc_type,
                "model": chunks[0].model,
                "model_year": chunks[0].model_year,
                "language": chunks[0].language,
                "checksum_sha256": "0" * 64,
                "retrieved_at": "2026-11-02T00:00:00Z",
            }
        )
        return [doc], [c for c in chunks if c.doc_id == doc.doc_id], {}


def test_at_loads_once_per_snapshot_and_closes_the_old_one(monkeypatch):
    built, closed = [], []

    def fake_load(settings, *, config, snapshot):
        built.append(snapshot.snapshot_id)
        retrievers = Retrievers(snapshot.snapshot_id, config, {}, snapshot.documents)
        retrievers.close = lambda: closed.append(snapshot.snapshot_id)
        return retrievers

    monkeypatch.setattr(live_module, "load_retrievers", fake_load)
    snapshots = Snapshots("snap-a")
    live = LiveRetrievers(Settings(_env_file=None), snapshots)
    first = live.at("snap-a")
    assert live.at("snap-a") is first and live.active() is first
    assert first.documents and built == ["snap-a"]
    snapshots.active = "snap-b"
    assert live.active().snapshot_id == "snap-b"
    assert built == ["snap-a", "snap-b"] and closed == ["snap-a"]


def test_no_snapshot_serves_nothing():
    live = LiveRetrievers(Settings(_env_file=None), Snapshots(None))
    served = live.active()
    assert served.snapshot_id is None and served.documents == {}
    assert live["hybrid_rrf"].search("áp suất lốp") == []
