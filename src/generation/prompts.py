"""Load prompt có version từ configs/prompts/*.vN.md; định dạng số trang cho citation."""

from __future__ import annotations

from src.core.config import load_prompt  # noqa: F401


def format_pages(page_start: int, page_end: int) -> str:
    """`trang X` hoặc `trang X-Y` (số trang PDF); dùng chung cho prompt và CLI."""
    return f"trang {page_start}" if page_end == page_start else f"trang {page_start}-{page_end}"
