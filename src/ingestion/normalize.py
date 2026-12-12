"""Normalize extracted text without changing source bytes or their checksum."""

import unicodedata


def normalize_text(text: str, location: str) -> tuple[str, list[str]]:
    count = text.count("\x00")
    warnings = [f"Removed {count} NUL character(s) from {location}"] if count else []
    return unicodedata.normalize("NFC", text.replace("\x00", "")), warnings
