"""The ordinary ingest/export/vector/live-agent path handles native and reviewed OCR together."""

import json
import shutil
from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from src.api.agent_service import AgentChatService
from src.api.schemas import AgentChatRequest
from src.core.config import Settings
from src.domain.documents import Document
from src.domain.registry import Registry
from src.ingestion.ocr.reviewed import REVIEW_LOCK
from src.ingestion.wiring import build_ingestion, make_chunker
from src.retrieval.indexer import VectorIndexer
from src.retrieval.live import LiveRetrievers
from src.storage import tool_models as tm
from src.storage.repositories.registry import RegistryStore
from src.storage.repositories.snapshots import SnapshotStore
from src.storage.vector_store import PgVectorStore
from src.tools.runtime import ToolRuntime
from tests.unit.fakes import FakeEmbedder
from tests.unit.test_agent import ScriptedLLM, _final_json, _search

pytestmark = pytest.mark.integration
REPO = Path(__file__).resolve().parents[2]


def source_pdf(entry: dict) -> Path:
    # Khóa OCR ghi đường dẫn theo repo của team (data/team-4.1/...); ở repo này là data/...
    return REPO / entry["source_pdf"].replace("data/team-4.1/", "data/", 1)


def test_common_pipeline_index_and_agent_share_one_ocr_profile(
    postgres_store, publish, tmp_path, make_document, monkeypatch
):
    reviewed = REPO / "data" / REVIEW_LOCK
    entries = json.loads(reviewed.read_text())["documents"]
    if not all((source_pdf(e)).exists() for e in entries):
        pytest.skip("Download the three original manual PDFs; no legacy OCR bundle is needed")
    store, engine, _ = postgres_store
    app_dir = REPO
    settings = Settings(
        _env_file=None,
        database_url=engine.url.render_as_string(hide_password=False),
        data_dir=tmp_path,
        config_path=app_dir / "configs/base.yaml",
        reviewed_ocr=True,
    )
    shutil.copytree(reviewed.parent, tmp_path / REVIEW_LOCK.parent)
    (tmp_path / "registry").mkdir()
    shutil.copyfile(REPO / "data/registry/registry.yaml", tmp_path / "registry/registry.yaml")
    # Snapshot chép catalog xe từ DB: nạp danh mục xe để agent nhận ra "Fadil" trong câu hỏi
    registry = yaml.safe_load((tmp_path / "registry/registry.yaml").read_text(encoding="utf-8"))
    vehicles = RegistryStore(store.sessions)
    vehicles.apply(Registry(vehicles=Registry.model_validate(registry).vehicles))

    pipeline = build_ingestion(settings, store)
    for entry in entries:
        result = pipeline.ingest(
            source_pdf(entry),
            Document.model_validate(entry["document"]),
        )
        assert result.status == "stored"
        excluded = {int(n) for n in entry.get("excluded_pages", {})}
        assert not {c.page_start for c in result.chunks} & excluded
    figures = store.list_figures([entry["document"]["doc_id"] for entry in entries])
    assert len(figures) == 615
    assert all((tmp_path / "processed" / figure.image_path).is_file() for figure in figures)
    assert all(figure.chunk_id is None and figure.vlm_model == "none" for figure in figures)
    first = entries[0]
    repeated = pipeline.ingest(
        source_pdf(first),
        Document.model_validate(first["document"]),
    )
    assert repeated.status == "duplicate"
    assert len(store.list_figures([entry["document"]["doc_id"] for entry in entries])) == 615
    native = tmp_path / "native.md"
    native.write_text("# Native policy\nTài liệu chung để kiểm tra cùng một luồng ingest.")
    pipeline.ingest(native, make_document(native, doc_id="native-policy", model=None))
    chunks = store.list_chunks()
    assert not any("[Đầu trang nguồn:" in chunk.text for chunk in chunks)
    config = make_chunker(settings).config_hash()
    assert len(store.list_documents()) == 4
    assert {c.chunk_config_hash for c in chunks} == {config}

    embedder = FakeEmbedder(dim=1536, model_name="fake/unified-ocr-1536")
    indexer = VectorIndexer(embedder, PgVectorStore(store.sessions))
    indexer.index(chunks)
    calls = len(embedder.calls)
    indexer.index(chunks)
    assert len(embedder.calls) == calls
    monkeypatch.setattr("src.retrieval.factory.make_embedder", lambda _: embedder)
    api_settings = settings.model_copy(update={"reviewed_ocr": False})
    snapshot_id = publish(config, catalog=vehicles.catalog()[0])
    live = LiveRetrievers(api_settings, SnapshotStore(store.sessions))
    runtime = ToolRuntime(api_settings, store.sessions, live=live)
    service = AgentChatService(
        api_settings, live, lambda r: r, store.list_figures, runtime.traces.record_trace,
        tools=runtime,
    )  # fmt: skip
    service._llm = ScriptedLLM(
        _search({"query": "Dung tích xy lanh 1399", "model": "Fadil"}),
        _final_json("answer", "Dung tích xy lanh của Fadil là 1399 cm³ [1]."),
    )
    try:
        answer = service.answer(AgentChatRequest(question="Dung tích xy lanh Fadil bao nhiêu?"))
        assert answer.behavior == "answer"
        assert all(c.chunk.doc_id == "fadil-owner-manual-vi--my2019" for c in answer.context)
        assert any(c.page_start == 204 for c in answer.citations)
        with engine.connect() as connection:
            trace = connection.execute(select(tm.traces.c.payload)).scalar_one()
        assert trace["snapshot_id"] == snapshot_id
        assert trace["status"] == "ok"
    finally:
        if live._current is not None:
            live._current.close()
