import numpy as np
import pytest

from src.indexing.vector_store import InMemoryVectorStore, VectorStore
from tests.unit.fakes import load_chunks

MODEL = "fake/model"


@pytest.fixture
def chunks():
    return load_chunks()[:4]


def _store(chunks) -> InMemoryVectorStore:
    store = InMemoryVectorStore()
    # Chunk i có vector trùng trục i → query [1,0,0,0] gần chunk 0 nhất
    store.add(MODEL, [(c, list(np.eye(4)[i] * (i + 1))) for i, c in enumerate(chunks)])
    return store


def test_implements_protocol():
    assert isinstance(InMemoryVectorStore(), VectorStore)


def test_add_and_existing_ids(chunks):
    store = _store(chunks)
    assert store.existing_ids(MODEL) == {c.chunk_id for c in chunks}
    assert store.existing_ids("other/model") == set()


def test_add_overwrites_existing_vector(chunks):
    store = _store(chunks)
    store.add(MODEL, [(chunks[0], [0.0, 0.0, 0.0, 1.0])])
    hits = store.search(MODEL, [0.0, 0.0, 0.0, 1.0], top_k=2)
    assert {hits[0][0].chunk_id, hits[1][0].chunk_id} == {chunks[0].chunk_id, chunks[3].chunk_id}
    assert hits[0][1] == pytest.approx(1.0) and hits[1][1] == pytest.approx(1.0)


def test_update_chunks_keeps_vector(chunks):
    store = _store(chunks)
    moved = chunks[0].model_copy(update={"page_start": 99, "page_end": 99})
    store.update_chunks(MODEL, [moved])
    top = store.search(MODEL, [1.0, 0.0, 0.0, 0.0], top_k=1)[0]
    assert top[0] == moved
    assert top[1] == pytest.approx(1.0)


def test_retain_drops_other_chunks(chunks):
    store = _store(chunks)
    store.retain(MODEL, {chunks[1].chunk_id})
    assert store.existing_ids(MODEL) == {chunks[1].chunk_id}
    assert [c for c, _ in store.search(MODEL, [1.0, 0.0, 0.0, 0.0], top_k=4)] == [chunks[1]]


def test_search_scores_are_cosine_similarity(chunks):
    hits = _store(chunks).search(MODEL, [2.0, 0.0, 0.0, 0.0], top_k=4)
    assert hits[0][0] == chunks[0]
    assert hits[0][1] == pytest.approx(1.0)
    assert [s for _, s in hits[1:]] == pytest.approx([0.0, 0.0, 0.0])


def test_ties_broken_by_chunk_id(chunks):
    hits = _store(chunks).search(MODEL, [0.0, 0.0, 0.0, 0.0], top_k=4)
    ids = [c.chunk_id for c, _ in hits]
    assert ids == sorted(ids)


def test_top_k_and_doc_ids(chunks):
    store = _store(chunks)
    assert len(store.search(MODEL, [1.0, 1.0, 1.0, 1.0], top_k=2)) == 2
    assert store.search(MODEL, [1.0, 0.0, 0.0, 0.0], top_k=0) == []
    only = {chunks[3].doc_id}
    hits = store.search(MODEL, [1.0, 0.0, 0.0, 0.0], top_k=10, doc_ids=only)
    assert {c.doc_id for c, _ in hits} == only
    assert store.search(MODEL, [1.0, 0.0, 0.0, 0.0], top_k=10, doc_ids=set()) == []


def test_models_are_isolated(chunks):
    store = _store(chunks)
    assert store.search("other/model", [1.0, 0.0, 0.0, 0.0], top_k=5) == []


def test_delete_doc(chunks):
    store = _store(chunks)
    store.delete_doc(chunks[0].doc_id)
    assert all(c.doc_id != chunks[0].doc_id for c, _ in store.search(MODEL, [1.0] * 4, top_k=10))


def test_save_and_load_roundtrip(chunks, tmp_path):
    store = _store(chunks)
    path = tmp_path / "indexes" / "embeddings.npz"
    store.save(path)
    loaded = InMemoryVectorStore.load(path)
    assert loaded.existing_ids(MODEL) == store.existing_ids(MODEL)
    query = [0.3, 0.1, 0.9, 0.2]
    assert loaded.search(MODEL, query, top_k=4) == store.search(MODEL, query, top_k=4)
    assert not path.with_suffix(".tmp").exists()


def test_save_empty_store(tmp_path):
    path = tmp_path / "empty.npz"
    InMemoryVectorStore().save(path)
    assert InMemoryVectorStore.load(path).existing_ids(MODEL) == set()
