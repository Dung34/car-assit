"""Danh mục tài liệu theo xe và phiên bản trong DB (docs/DATA.md).

Chạy từ thư mục gốc repo:
    python -m scripts.registry import                 # data/registry/registry.yaml → DB trống
    python -m scripts.registry download [--model vf3]  # PDF của phiên bản → data/raw, kiểm checksum
    python -m scripts.registry validity               # nạp data/reviewed/validity/*.yaml vào DB
    python -m scripts.registry status                 # mọi xe, đánh dấu * bản hiện hành hôm nay
    python -m scripts.registry status --model vf3 --as-of 2025-12-31
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import yaml
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from scripts.scape.common.http import download_source, is_vinfast_url
from src.core.config import get_settings
from src.domain.catalog import name_key
from src.domain.registry import (
    VALIDITY_DIR,
    Registry,
    ValidityFile,
)
from src.domain.versions import current_versions, sort_date
from src.ingestion.source_paths import source_path
from src.storage.db import make_engine, make_session_factory
from src.storage.repositories.documents import PostgresDocumentStore
from src.storage.repositories.registry import RegistryStore

EXPORT_FILE = Path("registry") / "registry.yaml"

DATE_SOURCE = {
    "effective_date": "hiệu lực",
    "published_date": "phát hành",
    "retrieved_at": "lấy bản",
}


def version_line(row: dict, current: set[str]) -> str:
    field = next(f for f in DATE_SOURCE if row.get(f) is not None)
    years = ", ".join(
        f"{a['model_key']} {a['model_year_from'] or ''}–{a['model_year_to'] or ''}".rstrip(" –")
        for a in row["applies_to"]
    )
    facts = " · có bảng" if row["has_facts"] else ""
    return (
        f"    {'*' if row['doc_id'] in current else ' '} {row['doc_id']:<58} {row['status']:<8} "
        f"{sort_date(row)} ({DATE_SOURCE[field]}) · {row['num_chunks']} chunk{facts}"
        + (f" · {years}" if years else "")
    )


def print_group(title: str, rows: list[dict], current: set[str]) -> None:
    print(title)
    family = None
    for row in sorted(rows, key=lambda r: (r["doc_family"], sort_date(r), r["doc_id"])):
        if row["doc_family"] != family:
            family = row["doc_family"]
            print(f"  {family} [{row['doc_type']}, {row['scope']}, {row['source_tier']}]")
        print(version_line(row, current))


def status(store: RegistryStore, model: str | None, as_of: date) -> None:
    rows = store.overview()
    for vehicle in store.list_vehicles():
        key = vehicle["model_key"]
        if model and key != model:
            continue
        mine = [r for r in rows if any(a["model_key"] == key for a in r["applies_to"])]
        label = "ngừng bán" if vehicle["status"] == "discontinued" else "đang bán"
        years = ", ".join(map(str, vehicle["model_years"])) or "chưa rõ"
        print_group(
            f"{vehicle['name']} ({key}) · {label} · đời {years}",
            mine,
            current_versions(rows, as_of=as_of, model_key=key),
        )
    shared = [r for r in rows if r["scope"] != "vehicle"]
    if not model and shared:
        print_group("Chung cho mọi xe", shared, current_versions(shared, as_of=as_of))
    counts = Counter(r["status"] for r in rows)
    undated = sum(1 for r in rows if r["status"] == "approved" and r["effective_date"] is None)
    print(
        f"\nTổng {len(rows)} phiên bản: "
        + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
        + f" · approved chưa có effective_date: {undated} · * = hiện hành tại {as_of}"
    )


def import_registry(store: RegistryStore, data_dir: Path) -> None:
    """Nạp bản export trong Git vào DB mới. DB đã có danh mục thì dừng: sau khi vận hành, chỉnh
    sửa trên giao diện chỉ nằm trong DB và sẽ bị bản export cũ ghi đè."""
    if store.list_vehicles():
        raise ValueError("DB đã có danh mục xe; import chỉ dùng cho DB mới (khôi phục: backup DB)")
    path = data_dir / EXPORT_FILE
    registry = Registry.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    counts = store.apply(registry)
    print(f"{path} → DB: " + ", ".join(f"{k} {v}" for k, v in counts.items()))


def download(
    store: RegistryStore, documents: PostgresDocumentStore, data_dir: Path, model: str | None
) -> int:
    """Tải PDF của phiên bản chưa retired về đúng `source_path`, kiểm checksum theo registry.
    HDSD HTML tải bằng `scripts.fetch_om`; trang markdown bằng collector `scripts.scrape`."""
    failed = 0
    for row in store.overview():
        if row["status"] == "retired" or (
            model and all(a["model_key"] != model for a in row["applies_to"])
        ):
            continue
        document = documents.get_document(row["doc_id"])
        # Văn bản phí (cổng Chính phủ) do `scripts.tool_data sync` tải
        if document is None or document.format != "pdf" or document.doc_type == "fee_regulation":
            continue
        path = source_path(data_dir / "raw", document)
        if path.is_file():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            download_source(
                document.source_uri,
                path,
                expected_checksum=document.checksum_sha256,
                file_format=document.format,
                allowed_url=is_vinfast_url,
            )
        except (OSError, ValueError) as exc:  # Một nguồn lỗi (SSL, checksum) không dừng cả lô
            print(f"  lỗi {document.doc_id}: {exc}", file=sys.stderr)
            failed += 1
            continue
        print(f"  {document.doc_id} → {path}")
    return 1 if failed else 0


def load_validity(store: RegistryStore, data_dir: Path) -> None:
    """Nạp khoảng hiệu lực đã duyệt; bỏ khoảng ngày nguồn sai (docs/DATA.md mục 6)."""
    with store.sessions() as session:
        names = RegistryStore.model_keys_in(session)
    loaded = skipped = 0
    for path in sorted((data_dir / VALIDITY_DIR).glob("*.yaml")):
        review = ValidityFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        rows = []
        for period in review.effective_periods:
            if period.end_condition == "source_date_malformed":
                print(
                    f"  bỏ {review.doc_id} {period.period_id}: ngày trong nguồn sai, cần xử lý tay"
                )
                skipped += 1
                continue
            if unknown := [m for m in period.models if name_key(m) not in names]:
                raise ValueError(
                    f"{path.name} {period.period_id}: xe chưa có trong danh mục {unknown}"
                )
            rows.append(
                {
                    "period_id": period.period_id,
                    "section": period.section,
                    "page": period.evidence.page,
                    "valid_from": period.valid_from,
                    "valid_to": period.valid_to,
                    "end_condition": period.end_condition,
                    "date_basis": period.date_basis,
                    "date_precision": period.date_precision,
                    "model_keys": sorted({names[name_key(m)] for m in period.models}),
                    "evidence": period.evidence.text,
                    "review_notes": period.review_notes,
                }
            )
        store.replace_validity(review.doc_id, review.checksum_sha256, rows)
        loaded += len(rows)
    print(f"Nạp {loaded} khoảng hiệu lực; bỏ {skipped} khoảng ngày nguồn sai")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "command",
        choices=["status", "import", "download", "validity"],
    )
    parser.add_argument("--model", help="model_key, vd. vf3")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args(argv)
    settings = get_settings()
    if not settings.database_url:
        parser.error("Cần DATABASE_URL")
    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)
    store = RegistryStore(sessions)
    code = 0
    try:
        if args.command == "status":
            status(store, args.model, args.as_of)
        elif args.command == "import":
            import_registry(store, settings.data_dir)
        elif args.command == "download":
            code = download(store, PostgresDocumentStore(sessions), settings.data_dir, args.model)
        else:
            load_validity(store, settings.data_dir)
    except SQLAlchemyError:
        print(
            "Không đọc/ghi được DB; kiểm tra kết nối/migration (không in credentials)",
            file=sys.stderr,
        )
        return 1
    except (ValueError, OSError, ValidationError) as exc:
        print(f"Registry: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
