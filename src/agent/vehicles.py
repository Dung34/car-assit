"""Nhận diện mẫu xe trong lời người dùng theo tên và alias trong danh mục xe của snapshot.

Mẫu xe chỉ lấy từ chữ người dùng gõ, không lấy từ LLM hay tài liệu tìm được.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from functools import lru_cache

from src.domain.catalog import strip_accents


def _fold(text: str) -> str:
    """Bỏ dấu, chữ thường: "Lạc Hồng" và "lac hong" so khớp như nhau."""
    return strip_accents(text.casefold())


@lru_cache(maxsize=512)
def _pattern(name: str) -> re.Pattern[str]:
    # "VF 3" khớp "vf3", "VF-3", "vf 3" nhưng không khớp "vf35" hay "avf 3"
    parts = [re.escape(p) for p in re.findall(r"[a-z]+|\d+(?:[.,]\d+)?", _fold(name))]
    return re.compile(r"(?<![a-z0-9])" + r"[\s\-]*".join(parts) + r"(?![a-z0-9])")


def detect_models(texts: Iterable[str], names: Mapping[str, list[str]]) -> list[str]:
    """Các mẫu xe được nhắc trong `texts`, theo thứ tự xuất hiện đầu tiên.

    Tên nằm gọn trong tên dài hơn của mẫu khác không tính: "VF 8 thế hệ mới" chỉ là mẫu đó, không
    kèm "VF 8".
    """
    folded = " \n ".join(_fold(t) for t in texts)
    spans = [
        (m.start(), m.end(), model)
        for model, aliases in names.items()
        for a in aliases
        for m in _pattern(a).finditer(folded)
    ]
    first: dict[str, int] = {}
    for start, end, model in spans:
        covered = any(
            other != model and s <= start and end <= e and e - s > end - start
            for s, e, other in spans
        )
        if not covered and start < first.get(model, len(folded) + 1):
            first[model] = start
    return sorted(first, key=lambda model: (first[model], model))


# "đời 2022", "đời xe 2022", "model year 2022", "MY2022" (đã bỏ dấu, chữ thường)
_YEAR_WORDS = re.compile(r"(?<![a-z0-9])(?:doi(?:\s+xe)?|model\s*year|my)[\s\-]*(20\d{2})(?!\d)")


def detect_model_year(text: str, names: Mapping[str, list[str]]) -> int | None:
    """Đời xe người dùng nêu: "đời 2022", "MY2022" hoặc năm ngay sau tên xe ("VF 8 2022").

    Năm đứng riêng ("mua năm 2022") là năm mua, không phải đời xe. Nêu nhiều đời khác nhau thì
    trả None để LLM tự chọn đời cho từng lần tìm.
    """
    folded = _fold(text)
    years = {int(m) for m in _YEAR_WORDS.findall(folded)}
    for aliases in names.values():
        for alias in aliases:
            after = re.compile(_pattern(alias).pattern + r"[\s\-]*(20\d{2})(?!\d)")
            years.update(int(m) for m in after.findall(folded))
    return years.pop() if len(years) == 1 else None
