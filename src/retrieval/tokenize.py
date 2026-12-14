"""Tokenizer cho BM25: NFC, chữ thường, tách theo \\w+, giữ dấu tiếng Việt.

Dùng chung cho chunk (lúc index) và query (lúc search) để hai phía ra cùng token.
"""

from __future__ import annotations

import re
import unicodedata

from src.domain.catalog import strip_accents

_TOKEN_RE = re.compile(r"\w+")

BM25_TOKENIZER_VERSION = "bigram-unaccent-v1"  # Đổi cách sinh term thì tăng để ra hash run mới


def normalize(text: str) -> str:
    """Chữ thường rồi NFC. Chạy NFC sau cùng để ghép lại dấu nếu input là NFD."""
    return unicodedata.normalize("NFC", text.lower())


def tokenize(text: str) -> list[str]:
    """Tách token chữ/số. Không bỏ dấu: "lốp" và "lop" là hai token khác nhau."""
    return _TOKEN_RE.findall(normalize(text))


def bm25_terms(text: str) -> list[str]:
    """Term cho BM25: token gốc, bigram, và bản không dấu của cả hai.

    Tiếng Việt tách theo âm tiết nên bigram giữ được cụm từ (`áp_suất`). Giữ cả bản có dấu để
    query có dấu vẫn ưu tiên đúng từ (`dầu` so với `đầu`) khi bản không dấu trùng nhau.
    """
    tokens = tokenize(text)
    terms = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:], strict=False)]
    plain = [strip_accents(token) for token in tokens]
    unaccented = plain + [f"{a}_{b}" for a, b in zip(plain, plain[1:], strict=False)]
    return terms + [term for term, base in zip(unaccented, terms, strict=True) if term != base]
