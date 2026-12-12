"""Tokenizer cho BM25: NFC, chữ thường, tách theo \\w+, giữ dấu tiếng Việt.

Dùng chung cho chunk (lúc index) và query (lúc search) để hai phía ra cùng token.
"""

from __future__ import annotations

import re
import unicodedata

_TOKEN_RE = re.compile(r"\w+")


def normalize(text: str) -> str:
    """Chữ thường rồi NFC. Chạy NFC sau cùng để ghép lại dấu nếu input là NFD."""
    return unicodedata.normalize("NFC", text.lower())


def tokenize(text: str) -> list[str]:
    """Tách token chữ/số. Không bỏ dấu: "lốp" và "lop" là hai token khác nhau."""
    return _TOKEN_RE.findall(normalize(text))
