"""Danh mục xe cho snapshot và tool: dựng từ `VehicleModel`, có hash, resolve alias kiểm tra mơ hồ.

Nguồn duy nhất là bảng `vehicle_models` (docs/DATA.md); snapshot chép danh mục lúc tạo.
"""

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable

from pydantic import Field, model_validator

from src.domain.registry import VehicleModel
from src.domain.structured import StrictModel


def strip_accents(text: str) -> str:
    """Bỏ dấu tiếng Việt, kể cả `đ` vốn không tách được bằng NFD."""
    decomposed = unicodedata.normalize("NFD", text.replace("đ", "d"))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def name_key_spaced(value: str) -> str:
    """Như name_key nhưng giữ ranh giới từ (bỏ tiền tố theo từ, tạo key dạng a-b-c)."""
    return " ".join(name_key(word) for word in value.split())


def same_model(a: str, b: str) -> bool:
    """`VF 3`, `VF3`, `vf 3` là cùng một xe."""
    return "".join(a.split()).casefold() == "".join(b.split()).casefold()


def name_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", strip_accents(value.casefold()))


class VehicleEntry(StrictModel):
    model: str = Field(min_length=1)
    group: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)


class Catalog(StrictModel):
    vehicles: list[VehicleEntry]

    @model_validator(mode="after")
    def unique(self):
        names = [name_key(v.model) for v in self.vehicles]
        if len(names) != len(set(names)):
            raise ValueError("Trùng mẫu xe trong danh mục")
        return self


def catalog_of(vehicles: Iterable[VehicleModel]) -> tuple[list[dict], str]:
    """(dòng `{model, group, aliases}` theo tên, hash): dạng lưu vào `snapshots.catalog`."""
    entries = [
        VehicleEntry(model=v.name, group=v.group.value, aliases=list(v.aliases))
        for v in sorted(vehicles, key=lambda v: v.name)
    ]
    rows = [v.model_dump() for v in Catalog(vehicles=entries).vehicles]
    digest = hashlib.sha256(
        json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    return rows, digest


def vehicle_names(catalog: Iterable[dict]) -> dict[str, list[str]]:
    """model → [model, *aliases], để nhận diện xe trong lời người dùng."""
    return {row["model"]: [row["model"], *row.get("aliases", [])] for row in catalog}


def resolve_model(value: str, catalog: list[dict]) -> str | None:
    key = name_key(value)
    matches = {
        v["model"]
        for v in catalog
        if key in {name_key(x) for x in (v["model"], *v.get("aliases", []))}
    }
    return next(iter(matches)) if len(matches) == 1 else None
