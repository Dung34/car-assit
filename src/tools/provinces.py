"""Chuẩn hóa tên tỉnh/thành phía server; một nguồn cho tool lăn bánh và dữ liệu `fee_rules`.

Khóa tỉnh = `name_key` của tên sau khi bỏ tiền tố "tỉnh"/"thành phố"/"TP", trừ hai alias quen thuộc
`hanoi`, `hcmc` (trùng quy ước của find_location). Cột `fee_rules.region` phải dùng đúng khóa này.
"""

from __future__ import annotations

import re
import unicodedata

from src.domain.catalog import name_key, name_key_spaced

_ALIASES = {
    "hanoi": {"hanoi", "hn", "thudohanoi"},
    "hcmc": {"hcmc", "hcm", "tphcm", "hochiminh", "saigon", "sg"},
}
_PREFIX = re.compile(r"^(tinh|thanh pho|thanhpho|tp\.?)\s+", re.I)


def province_key(value: str) -> str | None:
    text = unicodedata.normalize("NFC", value).strip()
    text = _PREFIX.sub("", name_key_spaced(text))
    key = name_key(text)
    if not key:
        return None
    return next((canon for canon, names in _ALIASES.items() if key in names), key)
