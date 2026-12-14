"""Bộ chunk không phá hủy (DATA.md §5): output đổi → bộ mới, bộ cũ và vector cũ giữ nguyên."""

import pytest
from sqlalchemy import func, insert, select

from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.parsers.markdown import MarkdownParser
from src.storage.models import chunk_embeddings, chunk_sets, chunks

pytestmark = pytest.mark.integration


def test_changed_output_adds_a_set_and_keeps_old_chunks_and_vectors(
    postgres_store, tmp_path, make_document
):
    store, engine, _ = postgres_store
    path = tmp_path / "ocr-document.md"
    path.write_text("# ocr\nNội dung cũ.", encoding="utf-8")
    doc = make_document(path, doc_id="ocr-document")
    original = FixedSizeChunker().chunk(MarkdownParser().parse(path, doc))
    config = original[0].chunk_config_hash

    first = store.write(doc, original)
    assert first.status == "stored" and first.chunks[0].set_key == config
    assert first.chunks[0].chunk_id == original[0].chunk_id  # bộ đầu giữ chunk_id cũ
    with engine.begin() as conn:
        conn.execute(
            insert(chunk_embeddings).values(
                chunk_id=original[0].chunk_id, embedding_model="fake", embedding=[0.0] * 1536
            )
        )

    changed = [original[0].model_copy(update={"text": "Nội dung OCR đã sửa."})]
    second = store.write(doc, changed)
    assert second.status == "rechunked"
    new_key = second.chunks[0].set_key
    assert new_key != config and second.chunks[0].chunk_id == f"ocr-document#{new_key}#00000"
    # Phục vụ bộ mới; bộ cũ và vector cũ vẫn còn cho snapshot cũ
    assert [c.text for c in store.list_chunks(doc.doc_id)] == ["Nội dung OCR đã sửa."]
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(chunks)).scalar_one() == 2
        assert conn.execute(select(chunk_embeddings.c.chunk_id)).scalars().all() == [
            original[0].chunk_id
        ]
    assert store.write(doc, changed).status == "duplicate"

    # Quay lại output cũ: dùng lại bộ đầu, không tạo chunk mới
    back = store.write(doc, original)
    assert back.status == "rechunked" and back.chunks[0].set_key == config
    assert [c.chunk_id for c in store.list_chunks(doc.doc_id)] == [original[0].chunk_id]
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(chunk_sets)).scalar_one() == 2
