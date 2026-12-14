"""Mask ở biên: câu hỏi, tool input, trace và text tài liệu lúc ingest; contact ở form riêng."""

import re
from collections import Counter

_COMPACT_HOTLINE = re.compile(r"1[89]00\d{4}(?:\d{2})?")

_PATTERNS = (
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")),
    ("PHONE", re.compile(r"(?<!\d)(?:\+84|0)[35789](?:[ .-]?\d){8}(?!\d)")),
    # Số viết liền cần nhãn liên hệ vì cùng định dạng với số tiền và mã nghiệp vụ.
    (
        "HOTLINE",
        re.compile(
            r"(?<!\d)1[89]00[ .]\d(?:[ .]?\d){3}(?:(?:[ .]?\d){2})?(?!\d|[.,]\d)"
            r"|(?:(?<=gọi )|(?<=gọi: )|(?<=hotline )|(?<=hotline: )|"
            r"(?<=tổng đài )|(?<=tổng đài: )|(?<=liên hệ )|(?<=liên hệ: ))"
            r"1[89]00\d{4}(?:\d{2})?(?!\d|[.,]\d)",
            re.IGNORECASE,
        ),
    ),
    ("VIN", re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")),
    ("PLATE", re.compile(r"\b\d{2}[A-Z]{1,2}[- ]?\d{3}[.]?\d{2}\b")),
    ("ID", re.compile(r"(?<!\d)\d{12}(?!\d)")),
)


def mask_counted(value: str, counts: Counter[str], *, keep_hotlines: bool = False) -> str:
    """Như `mask_text`, cộng số lần mask theo loại vào `counts`; không giữ giá trị gốc."""
    for label, pattern in _PATTERNS:
        if keep_hotlines and label == "HOTLINE":
            continue
        value, count = pattern.subn(f"<{label}>", value)
        if count:
            counts[label] += count
    return value


def mask_text(value: str, *, keep_hotlines: bool = False) -> str:
    return mask_counted(value, Counter(), keep_hotlines=keep_hotlines)


def mask_payload(value):
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, list):
        return [mask_payload(item) for item in value]
    if isinstance(value, dict):
        return {
            key: "<HOTLINE>"
            if key in {"hotline", "service_hotline"}
            and isinstance(item, str)
            and _COMPACT_HOTLINE.fullmatch(item.strip())
            else mask_payload(item)
            for key, item in value.items()
        }
    return value
