"""Collector source entries, atomic catalog writes và danh mục xe từ bản export registry."""

import os
import tempfile
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import Field, model_validator

from src.domain.catalog import catalog_of
from src.domain.documents import Document
from src.domain.registry import Registry


class SourceEntry(Document):
    """Collector input; checksum and acquisition time are completed after downloading."""

    checksum_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    retrieved_at: datetime | None = None

    @model_validator(mode="after")
    def validate_metadata(self):
        if not self.title.strip() or not self.source_uri.strip():
            raise ValueError("Source title and source_uri must not be blank")
        if any(isinstance(value, str) and "\x00" in value for value in self.model_dump().values()):
            raise ValueError("Source metadata contains NUL")
        if self.retrieved_at is not None and self.retrieved_at.utcoffset() is None:
            raise ValueError("Source retrieved_at requires a timezone")
        return self


def write_source_manifest(path: Path, payload: dict) -> None:
    """Preserve leading comments and replace the manifest atomically."""
    header = []
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    for line in current.splitlines(keepends=True):
        if line.startswith("#") or not line.strip():
            header.append(line)
        else:
            break
    temporary = None
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as output:
            temporary = output.name
            output.writelines(header)
            yaml.safe_dump(payload, output, allow_unicode=True, sort_keys=False, width=1000)
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def vehicle_catalog(data_dir: Path) -> list[dict]:
    """Danh mục xe từ `registry/registry.yaml` cho báo cáo độ phủ của script; thiếu file thì rỗng.
    Code chạy thật đọc DB hoặc snapshot."""
    path = data_dir / "registry" / "registry.yaml"
    if not path.is_file():
        return []
    registry = Registry.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    return catalog_of(registry.vehicles)[0]
