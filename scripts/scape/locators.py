"""CLI: tải locator VinFast từ CDN, tách theo nhóm và lọc theo thành phố.

Chạy từ thư mục gốc repo:
    python -m scripts.scrape locators                         # Hà Nội + TP.HCM, bản mới nhất
    python -m scripts.scrape locators --city hanoi
    python -m scripts.scrape locators --input path/locators.json --out path/output

Chỉ gọi file tĩnh trên CDN. Nguồn trả lỗi hoặc chặn thì dừng, không tìm cách vượt.
province_id trong nguồn khá nhiễu nên thành phố được suy ra từ mã, toạ độ và địa chỉ; dòng không
chắc chắn có needs_review=True.
Raw được lưu tại DATA_DIR/raw/vinfast_locators/.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from src.core.config import get_settings
from src.domain.locations import LOCATION_GROUPS as GROUPS
from src.ingestion.export import _atomic_write
from src.ingestion.locations import load_rows, locator_provenance_path, parse_point

CDN = "https://static-cms-prod.vinfastauto.com/locators/"
USER_AGENT = "Team4.1-Scraper/1.0"
TIMEOUT = 60
K = 15
CELL = 0.05
MIN_CONFIDENT_SHARE = 0.8

CITIES = {"hanoi": ("2483", "Hà Nội"), "hcmc": ("5072", "TP.HCM")}
BOXES = {"2483": (20.3, 21.6, 105.1, 106.2), "5072": (10.0, 11.8, 106.1, 107.8)}
CITY_ADDRESS = {
    "2483": re.compile(r"hà nội|ha noi", re.I),
    "5072": re.compile(
        r"hồ chí minh|ho chi minh|tp\.?\s?hcm|\bhcm\b|sài gòn|thủ đức|bình dương|vũng tàu|bà rịa",
        re.I,
    ),
}
_PROVINCES = (
    "đồng nai|tây ninh|bình phước|long an|an giang|lâm đồng|bình thuận|đồng tháp|tiền giang|"
    "bến tre|vĩnh long|cần thơ|bắc ninh|bắc giang|hưng yên|phú thọ|vĩnh phúc|hòa bình|hoà bình|"
    "ninh bình|hà nam|nam định|thái bình|thái nguyên|hải dương|hải phòng|thanh hóa|thanh hoá|"
    "nghệ an|đà nẵng"
)
OTHER_PROVINCE = re.compile(rf"{_PROVINCES}|biên ho[àa]|đồng phú|vĩnh yên", re.I)
STREET_NAME = re.compile(rf"(xa lộ|đường|phố|quốc lộ|ql)\s*(hà nội|bình dương|{_PROVINCES})", re.I)
FIELDS = [
    "entity_id", "city", "match_basis", "needs_review", "subtypes", "name", "address", "lat", "lng",
    "province_id", "district_id", "hotline", "hotline_xdv", "code", "store_id", "status",
    "category_name", "category_slug", "open_time_sales", "close_time_sales", "open_time_service",
    "close_time_service", "store_type", "store_model", "dong_son", "access_type", "party_id",
    "charging_publish", "charging_status", "parking_fee", "has_link", "charging_avaiable_date",
    "get_direction",
]  # fmt: skip


def fetch(url: str) -> bytes:
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=TIMEOUT) as response:
        return response.read()


def in_city_box(point: tuple[float, float] | None) -> bool:
    return point is not None and any(
        low_lat <= point[0] <= high_lat and low_lng <= point[1] <= high_lng
        for low_lat, high_lat, low_lng, high_lng in BOXES.values()
    )


def build_grid(rows: list[dict]) -> dict[tuple[int, int], list[dict]]:
    grid: dict[tuple[int, int], list[dict]] = collections.defaultdict(list)
    for row in rows:
        if row["_point"] and row.get("province_id"):
            lat, lng = row["_point"]
            grid[int(lat / CELL), int(lng / CELL)].append(row)
    return grid


def nearest_province(row: dict, grid: dict) -> tuple[str | None, float]:
    """Khử nhiễu province_id bằng đa số của K điểm gần nhất."""
    lat, lng = row["_point"]
    cell_lat, cell_lng = int(lat / CELL), int(lng / CELL)
    found: list[dict] = []
    for ring in range(1, 13, 2):
        found = [
            other
            for x in range(cell_lat - ring, cell_lat + ring + 1)
            for y in range(cell_lng - ring, cell_lng + ring + 1)
            for other in grid.get((x, y), ())
            if other is not row
        ]
        if len(found) >= K * 2:
            break
    if not found:
        return None, 0
    scale = math.cos(math.radians(lat))
    found.sort(key=lambda o: (o["_point"][0] - lat) ** 2 + ((o["_point"][1] - lng) * scale) ** 2)
    label, count = collections.Counter(o["province_id"] for o in found[:K]).most_common(1)[0]
    return label, count / len(found[:K])


def classify(
    province_id: str | None,
    address: str,
    has_point: bool,
    label: str | None,
    share: float,
) -> tuple[str | None, str | None, bool]:
    """Trả (province_id đã chốt, căn cứ, cần kiểm tra); địa chỉ ghi tỉnh khác thì không nhận."""
    text = STREET_NAME.sub(" ", address)
    named = next((pid for pid, pattern in CITY_ADDRESS.items() if pattern.search(text)), None)
    other = bool(OTHER_PROVINCE.search(text))
    if not has_point:
        city = province_id if province_id in CITY_ADDRESS else named
        return city, "no_valid_coords", True
    if label in CITY_ADDRESS:
        if province_id == label:
            return label, "id+geo", bool(other or (named and named != label))
        if named == label:
            return label, "geo+address", False
        if other or named:
            return None, None, False
        basis = "geo_over_id" if province_id else "geo_only"
        return label, basis, bool(province_id) or share < MIN_CONFIDENT_SHARE
    if province_id in CITY_ADDRESS:
        if named == province_id:
            return province_id, "id+address_coords_conflict", True
        if not other:
            return province_id, "id_only", True
    return None, None, False


def split_groups(rows: list[dict], cities: list[str]) -> dict[str, list[dict]]:
    wanted = {CITIES[city][0]: CITIES[city][1] for city in cities}
    for row in rows:
        row["_point"] = parse_point(row)
    grid = build_grid(rows)
    groups: dict[str, list[dict]] = {group: [] for group in GROUPS}
    for row in rows:
        label, share = None, 0.0
        if in_city_box(row["_point"]):
            label, share = nearest_province(row, grid)
        city, basis, review = classify(
            row.get("province_id"), row["address"], row["_point"] is not None, label, share
        )
        if city not in wanted:
            continue
        swapped = row["_point"] is not None and float(row["lat"]) != row["_point"][0]
        fixed = {"lat": str(row["_point"][0]), "lng": str(row["_point"][1])} if swapped else {}
        for group, types in GROUPS.items():
            subtypes = [types[kind] for kind in row["multiple_type"] if kind in types]
            if subtypes:
                groups[group].append(
                    {field: row.get(field) for field in FIELDS}
                    | fixed
                    | {
                        "city": wanted[city],
                        "match_basis": basis,
                        "needs_review": review or swapped,
                        "subtypes": "|".join(subtypes),
                    }
                )
    return groups


def to_csv(items: list[dict]) -> str:
    output = io.StringIO(newline="")
    output.write("﻿")  # Excel cần BOM để đọc đúng tiếng Việt.
    writer = csv.DictWriter(output, FIELDS)
    writer.writeheader()
    writer.writerows(items)
    return output.getvalue()


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Console Windows mặc định không in được tiếng Việt.
    sys.stderr.reconfigure(encoding="utf-8")
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--city", nargs="+", choices=sorted(CITIES), default=sorted(CITIES))
    parser.add_argument("--input", type=Path, help="File locator đã tải; bỏ qua bước gọi CDN")
    parser.add_argument(
        "--out", type=Path, default=settings.data_dir / "processed" / "vinfast_locators"
    )
    args = parser.parse_args(argv)

    try:
        if args.input:
            raw, source = args.input.read_bytes(), args.input.name
        else:
            meta = json.loads(fetch(f"{CDN}locators-meta.json"))
            source = f"{CDN}{meta['full']}"
            raw = fetch(source)
        rows = load_rows(raw)
    except (OSError, URLError, KeyError, ValueError, EOFError) as e:
        print(f"không lấy được dữ liệu locator: {e}; dừng lại", file=sys.stderr)
        return 1
    if not args.input and len(rows) != meta["count"]:
        print(f"nguồn có {len(rows)} dòng, meta ghi {meta['count']}; dừng lại", file=sys.stderr)
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    if not args.input:
        raw_dir = settings.data_dir / "raw" / "vinfast_locators"
        raw_dir.mkdir(parents=True, exist_ok=True)
        suffix = ".json.gz" if raw[:2] == b"\x1f\x8b" else ".json"
        raw_path = raw_dir / f"vinfast-locators-{meta['generation']}{suffix}"
        _atomic_write(raw_path, raw)
        _atomic_write(
            locator_provenance_path(raw_path),
            json.dumps(
                {
                    "source": source,
                    "source_rows": len(rows),
                    "generation": meta["generation"],
                    "checksum_sha256": hashlib.sha256(raw).hexdigest(),
                    "retrieved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
        )
        print(f"Raw: {raw_path}")

    groups = split_groups(rows, args.city)
    counts = {}
    for group, items in groups.items():
        _atomic_write(args.out / f"{group}.csv", to_csv(items))
        _atomic_write(args.out / f"{group}.json", json.dumps(items, ensure_ascii=False, indent=1))
        counts[group] = len(items)
        review = sum(item["needs_review"] for item in items)
        print(f"{group}: {len(items)} điểm, {review} cần kiểm tra")
    provenance = {
        "source": source,
        "source_rows": len(rows),
        "checksum_sha256": hashlib.sha256(raw).hexdigest(),
        "retrieved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "license_note": "Dữ liệu công khai trên CDN VinFast; chưa xác minh điều khoản sử dụng",
        "cities": [CITIES[city][1] for city in args.city],
        "counts": counts,
    }
    _atomic_write(
        args.out / "provenance.json", json.dumps(provenance, ensure_ascii=False, indent=2)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
