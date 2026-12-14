"""Dữ kiện bảng cho tool: trích thông số HDSD, nạp bundle đã duyệt, phát hành snapshot.

Chạy từ thư mục gốc repo (sau `alembic upgrade head`); logic trích nằm ở `src/ingestion/facts/`:
    python -m scripts.tool_data specs                # HDSD HTML → raw/specs/*.yaml + REPORT.md
    python -m scripts.tool_data sync                 # phí → giá vinfastvn → thông số → snapshot
    python -m scripts.tool_data sync --no-activate   # chỉ tạo snapshot candidate
    python -m scripts.tool_data import --bundle reviewed.yaml --reviewed-by <tên>
    python -m scripts.tool_data import --manifest <manifest.yaml> --reviewed-by <tên> \
        --snapshot --activate --reason "Đã kiểm tra nguồn"

`sync` theo thứ tự:
1. Đăng ký văn bản thuế phí (manifest/fee_regulations.yaml) vào documents, không chunk;
   thiếu raw/fees/<doc_id>.pdf thì tải từ source_uri (chỉ nguồn nhà nước), checksum phải khớp.
2. Giá, phiên bản, màu, khuyến mại, mô tả và ảnh từ trang vinfastvn.
3. Thông số: chạy bước `specs` rồi nạp; bundle phí đã duyệt trong reviewed/fees. Bỏ bundle
   reviewed_by "chua-duyet".
4. Tạo snapshot với chunk config đang phục vụ và embedding model hiện tại, rồi kích hoạt.
Chạy lại không tạo trùng: batch trùng nội dung được giữ nguyên.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from scripts.scape.common.catalog import vehicle_catalog
from scripts.scape.common.http import download_source
from scripts.scape.inputs import load_manifest
from src.core.config import Settings, get_settings
from src.core.files import atomic_write, checksum_file
from src.domain.registry import family_of
from src.domain.sources import official_uri
from src.domain.structured import ReviewedBundle, Spec
from src.domain.tools import ToolFailure
from src.ingestion.facts.specs import (
    EXTRACTOR,
    NUMERIC,
    PENDING_REVIEWER,
    apply_fixes,
    extract,
    manual_manifests,
)
from src.ingestion.facts.vinfastvn import vinfastvn_bundle
from src.ingestion.source_paths import page_slug, source_path
from src.ingestion.wiring import make_chunker
from src.review.facts import import_reviewed
from src.storage.db import make_engine, make_session_factory
from src.storage.repositories.facts import FactStore
from src.storage.repositories.registry import RegistryStore
from src.storage.repositories.snapshots import SnapshotStore

# Cột của bảng độ phủ: thông số khách hay hỏi khi so sánh xe.
COVERAGE = [
    "length", "width", "wheelbase", "ground_clearance", "curb_weight", "payload",
    "motor_power_max", "motor_torque_max", "battery_usable_capacity", "top_speed",
    "turning_diameter", "tire_size",
]  # fmt: skip


def coverage_cell(specs: list[Spec], attribute: str) -> str:
    # width gồm cả width_with_mirrors / width_without_mirrors.
    rows = [s for s in specs if s.attribute == attribute or s.attribute.startswith(attribute + "_")]
    if not rows:
        return "—"
    if attribute in NUMERIC and all(s.value_num is None for s in rows):
        return "tách tay"
    return "có"


def coverage_lines(reports: dict[str, tuple[list[Spec], dict]], models: list[str]) -> list[str]:
    """Bảng mẫu xe × thông số chính; mẫu trong catalog chưa có HDSD HTML ghi riêng."""
    lines = [
        "## Độ phủ thông số chính",
        "",
        "`có`: đã có dòng; `tách tay`: chỉ có ô nhiều giá trị; `—`: HDSD không ghi.",
        "",
        "| Mẫu xe | doc_id | " + " | ".join(COVERAGE) + " |",
        "|---|---|" + "---|" * len(COVERAGE),
    ]
    covered = set()
    for doc_id, (specs, _) in reports.items():
        model = specs[0].model if specs else "?"
        covered.add(model)
        cells = " | ".join(coverage_cell(specs, attribute) for attribute in COVERAGE)
        lines.append(f"| {model} | {doc_id} | {cells} |")
    missing = [model for model in models if model not in covered]
    if missing:
        lines += ["", "Mẫu trong catalog chưa có thông số từ HDSD HTML: " + ", ".join(missing)]
    return lines


def write_report(
    path: Path, reports: dict[str, tuple[list[Spec], dict]], models: list[str]
) -> None:
    lines = [
        "# Thông số trích từ HDSD — chờ duyệt",
        "",
        f"Sinh bởi `scripts.tool_data specs` ({EXTRACTOR}). Không sửa tay file này.",
        "",
        "| doc_id | Dòng spec | Cần tách tay | Chưa ánh xạ | Bảng bỏ qua |",
        "|---|---:|---:|---:|---:|",
    ]
    for doc_id, (specs, report) in reports.items():
        lines.append(
            f"| {doc_id} | {len(specs)} | {len(report['split'])} | {len(report['unmapped'])} "
            f"| {len(report['skipped'])} |"
        )
    lines += ["", *coverage_lines(reports, models)]
    for doc_id, (_, report) in reports.items():
        lines += ["", f"## {doc_id}", ""]
        if not report["article"]:
            lines.append("- Không tìm thấy bài thông số kỹ thuật.")
        for title, key in (("Cần tách tay", "split"), ("Chưa ánh xạ", "unmapped")):
            lines += [f"- {title}: {item}" for item in report[key]]
    atomic_write(path, "\n".join(lines) + "\n")


def extract_specs(manifests: list[Path], data_dir: Path) -> list[ReviewedBundle]:
    """Sinh bundle vào raw/specs (không commit) và REPORT.md vào reviewed/specs; trả bundle."""
    reviewed = data_dir / "reviewed" / "specs"
    out = data_dir / "raw" / "specs"
    out.mkdir(parents=True, exist_ok=True)
    fixes_path = reviewed / "fixes.yaml"
    fixes = yaml.safe_load(fixes_path.read_text(encoding="utf-8")) if fixes_path.is_file() else {}
    bundles: list[ReviewedBundle] = []
    reports: dict[str, tuple[list[Spec], dict]] = {}
    for manifest in manifests:
        for doc in load_manifest(manifest):
            html_path = data_dir / "processed" / "manuals" / "html" / f"{doc.doc_id}.html"
            if doc.doc_type != "manual" or doc.format != "html" or not html_path.is_file():
                continue
            specs, report = extract(doc, html_path.read_text(encoding="utf-8"))
            specs = apply_fixes(doc.doc_id, specs, fixes)
            report["split"] = [
                f"{s.attribute}: {s.source_quote}"
                for s in specs
                if s.attribute in NUMERIC and s.value_num is None
            ]
            bundle = ReviewedBundle(
                doc_id=doc.doc_id,
                checksum_sha256=doc.checksum_sha256,
                doc_family=family_of(doc.doc_id),
                reviewed_by=fixes.get("reviewed_by") or PENDING_REVIEWER,
                extractor_version=EXTRACTOR,
                specs=specs,
            )
            payload = bundle.model_dump(mode="json", exclude_defaults=True)
            atomic_write(
                out / f"{doc.doc_id}.yaml",
                yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, width=100),
            )
            bundles.append(bundle)
            reports[doc.doc_id] = (specs, report)
            print(f"{doc.doc_id}: {len(specs)} dòng, {len(report['split'])} cần tách tay")
    models = [row["model"] for row in vehicle_catalog(data_dir)]
    reviewed.mkdir(parents=True, exist_ok=True)
    write_report(reviewed / "REPORT.md", dict(sorted(reports.items())), models)
    return bundles


def register_fee_sources(store: FactStore, data_dir: Path) -> None:
    for doc in load_manifest(data_dir / "manifest" / "fee_regulations.yaml"):
        path = source_path(data_dir / "raw", doc)
        if not path.is_file():
            try:
                download_source(
                    doc.source_uri,
                    path,
                    expected_checksum=doc.checksum_sha256,
                    file_format=doc.format,
                    allowed_url=lambda uri: official_uri(uri, government=True),
                )
            except OSError as exc:  # vd. moc.gov.vn thiếu chứng chỉ trung gian, proxy công ty
                raise ValueError(
                    f"{doc.doc_id}: không tải được ({exc}); tải bằng trình duyệt từ "
                    f"{doc.source_uri} rồi lưu vào {path}"
                ) from exc
            print(f"{doc.doc_id}: đã tải {path.name}")
        if checksum_file(path) != doc.checksum_sha256:
            raise ValueError(f"{doc.doc_id}: checksum {path} khác manifest")
        state = "đăng ký mới" if store.register_tool_source(doc) else "đã có"
        print(f"{doc.doc_id}: {state}")


def import_vinfastvn(store: FactStore, catalog: list[dict], data_dir: Path) -> None:
    root = data_dir / "processed" / "vinfastvn"
    for doc in load_manifest(data_dir / "manifest" / "vinfastvn.yaml"):
        page_path = root / page_slug(doc.source_uri) / "sections.json"
        if doc.model is None or not page_path.is_file():
            print(f"{doc.doc_id}: bỏ qua, chưa resolve mẫu xe hoặc thiếu {page_path}")
            continue
        page = json.loads(page_path.read_text(encoding="utf-8"))
        bundle = vinfastvn_bundle(doc, page, data_dir)
        batch = import_reviewed(store, bundle, catalog)
        print(f"{doc.doc_id}: {len(bundle.prices)} giá → {batch}")


def import_bundles(store: FactStore, catalog: list[dict], data_dir: Path) -> None:
    specs = extract_specs(manual_manifests(data_dir), data_dir)
    fees = [
        ReviewedBundle.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        for path in sorted((data_dir / "reviewed" / "fees").glob("*.yaml"))
    ]
    for bundle in specs + fees:
        if bundle.reviewed_by == PENDING_REVIEWER:
            print(f"{bundle.doc_id}: bỏ qua, chưa duyệt")
            continue
        rows = len(bundle.specs) + len(bundle.fee_rules)
        print(f"{bundle.doc_id}: {rows} dòng → {import_reviewed(store, bundle, catalog)}")


def publish(
    sessions, settings: Settings, *, activate: bool, actor: str, reason: str, bm25_only=False
) -> str:
    """Tạo snapshot ghim batch mới nhất của mọi tài liệu; `activate` thì kích hoạt luôn."""
    snapshots = SnapshotStore(sessions)
    catalog, catalog_hash = RegistryStore(sessions).catalog()
    chunk_config_hash = make_chunker(settings).config_hash()
    snapshot_id = snapshots.create_snapshot(
        catalog, catalog_hash, chunk_config_hash, None if bm25_only else settings.embedding_model
    )
    print(f"snapshot {snapshot_id} (chunk config {chunk_config_hash[:8]})")
    if activate:
        snapshots.activate(snapshot_id, "admin:" + actor, reason)
        print(f"đã kích hoạt {snapshot_id}")
    return snapshot_id


def sync(sessions, settings: Settings, args) -> None:
    store = FactStore(sessions)
    catalog, _ = RegistryStore(sessions).catalog()
    register_fee_sources(store, settings.data_dir)
    import_vinfastvn(store, catalog, settings.data_dir)
    import_bundles(store, catalog, settings.data_dir)
    publish(
        sessions,
        settings,
        activate=not args.no_activate,
        actor="sync_tool_data",
        reason="Đồng bộ bảng dữ kiện từ dữ liệu đã commit",
    )


def import_command(sessions, settings: Settings, args) -> None:
    store = FactStore(sessions)
    catalog, _ = RegistryStore(sessions).catalog()
    if args.bundle:
        bundle = ReviewedBundle.model_validate(yaml.safe_load(args.bundle.read_text("utf-8")))
        if bundle.reviewed_by != args.reviewed_by:
            raise ValueError("reviewed_by trong bundle khác người xác nhận CLI")
        print(import_reviewed(store, bundle, catalog, allow_synthetic=args.allow_synthetic))
    elif args.manifest:
        for doc in load_manifest(args.manifest):
            if store.registered(doc.doc_id):
                print(f"{doc.doc_id}: đã đăng ký, giữ nguyên batch bảng hiện có")
                continue
            bundle = ReviewedBundle(
                doc_id=doc.doc_id,
                checksum_sha256=doc.checksum_sha256,
                doc_family=family_of(doc.doc_id),
                reviewed_by=args.reviewed_by,
                extractor_version="manifest-registration-v1",
            )
            print(import_reviewed(store, bundle, catalog))
    if args.snapshot:
        publish(
            sessions,
            settings,
            activate=args.activate,
            actor=args.reviewed_by,
            reason=args.reason,
            bm25_only=args.bm25_only,
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    specs = commands.add_parser("specs", help="Trích thông số HDSD HTML; không ghi DB")
    specs.add_argument("manifests", nargs="*", type=Path, help="Mặc định: manifest HDSD")
    sync_cmd = commands.add_parser("sync", help="Nạp mọi dữ kiện đã commit rồi phát hành")
    sync_cmd.add_argument("--no-activate", action="store_true", help="Chỉ tạo snapshot candidate")
    imp = commands.add_parser("import", help="Nạp bundle đã duyệt hoặc đăng ký nguồn từ manifest")
    source = imp.add_mutually_exclusive_group()
    source.add_argument("--bundle", type=Path)
    source.add_argument("--manifest", type=Path)
    imp.add_argument("--reviewed-by", required=True)
    imp.add_argument("--snapshot", action="store_true")
    imp.add_argument("--activate", action="store_true")
    imp.add_argument("--reason", default="")
    imp.add_argument("--bm25-only", action="store_true")
    imp.add_argument("--allow-synthetic", action="store_true")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    if args.command == "specs":
        try:
            extract_specs(args.manifests or manual_manifests(settings.data_dir), settings.data_dir)
        except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
            print(f"Trích thông số: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.command == "import":
        if not (args.bundle or args.manifest or args.snapshot):
            parser.error("Cần --bundle/--manifest hoặc --snapshot")
        if args.activate and (not args.snapshot or not args.reason.strip()):
            parser.error("--activate cần --snapshot và --reason")
    if not settings.database_url:
        parser.error("Cần DATABASE_URL")
    engine = make_engine(settings.database_url)
    try:
        sessions = make_session_factory(engine)
        (sync if args.command == "sync" else import_command)(sessions, settings, args)
    except SQLAlchemyError:
        print(
            "Không ghi được tool data; kiểm tra kết nối/migration (không in credentials)",
            file=sys.stderr,
        )
        return 1
    except (ValueError, OSError, yaml.YAMLError, ValidationError, ToolFailure) as exc:
        print(f"Tool data: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
