import json
import unicodedata
from pathlib import Path

from src.retrieval.tokenize import bm25_terms, normalize, strip_accents, tokenize

FIXTURE = Path(__file__).parents[1] / "fixtures" / "retrieval" / "chunks.jsonl"


def _load_chunks() -> list[dict]:
    with FIXTURE.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_lowercase_and_keep_vietnamese_diacritics():
    assert tokenize("Đèn Cảnh Báo áp suất LỐP") == ["đèn", "cảnh", "báo", "áp", "suất", "lốp"]


def test_nfd_input_gives_same_tokens_as_nfc():
    text = "Bảo dưỡng định kỳ"
    nfd = unicodedata.normalize("NFD", text)
    assert nfd != text
    assert tokenize(nfd) == tokenize(text)


def test_normalize_returns_nfc():
    out = normalize(unicodedata.normalize("NFD", "Ổ CẮM SẠC"))
    assert out == "ổ cắm sạc"
    assert unicodedata.is_normalized("NFC", out)


def test_split_on_punctuation_and_keep_numbers():
    assert tokenize("VF8 (2024): 12.000 km, Recall@5!") == [
        "vf8",
        "2024",
        "12",
        "000",
        "km",
        "recall",
        "5",
    ]


def test_diacritics_are_not_stripped():
    assert tokenize("lốp") != tokenize("lop")


def test_empty_and_punctuation_only():
    assert tokenize("") == []
    assert tokenize("  ...,;!? ") == []


def test_fixture_chunks_all_produce_tokens():
    chunks = _load_chunks()
    assert len(chunks) >= 10
    for c in chunks:
        tokens = tokenize(c["text"])
        assert tokens, c["chunk_id"]
        assert all(t == t.lower() for t in tokens)


def test_fixture_uppercase_chunk_matches_lowercase_query():
    chunks = {c["chunk_id"]: c for c in _load_chunks()}
    upper = chunks["fx-vf6-2025-manual-vi#a1b2c3d4#00000"]
    assert set(tokenize("đèn cảnh báo pin cao áp")) <= set(tokenize(upper["text"]))


def test_fixture_query_matches_chunk_token_overlap():
    chunks = _load_chunks()
    query = set(tokenize("Pin cao áp được bảo hành bao lâu?"))

    def overlap(c: dict) -> int:
        return len(query & set(tokenize(c["text"])))

    best = max(chunks, key=overlap)
    assert best["chunk_id"] == "fx-vf6-warranty-vi#a1b2c3d4#00001"


def test_strip_accents_handles_d_with_stroke():
    assert strip_accents("đèn") == "den"
    assert strip_accents("ắc") == "ac"
    assert strip_accents("smart") == "smart"


def test_bm25_terms_add_bigrams_and_unaccented_forms():
    assert bm25_terms("áp suất") == ["áp", "suất", "áp_suất", "ap", "suat", "ap_suat"]


def test_bm25_terms_skip_unaccented_duplicates():
    assert bm25_terms("smart key") == ["smart", "key", "smart_key"]


def test_bm25_terms_of_empty_text():
    assert bm25_terms("") == []
