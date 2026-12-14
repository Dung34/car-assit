"""Tải sách hướng dẫn từ API om.vinfastauto.com, gộp thành một file HTML để ingest.

Chạy từ thư mục gốc repo; tuần tự, có giãn cách, mục đã có thì bỏ qua:
    python -m scripts.fetch_om --car VF3 --version 2026 --chapter 1272216 \\
        --doc-id vf3-owner-manual-vi--my2026
`--chapter` là id một mục bất kỳ của sách, lấy từ URL trang (`lv2`).
Sau khi gộp, tải ảnh hình, ảnh số của bảng chú giải và icon trong câu vào `raw/<doc-id>/images/`
(ảnh đã có thì bỏ qua). Chỉ tải ảnh cho file đã gộp:
`python -m scripts.fetch_om --doc-id <id> --images-only`.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from pathlib import Path

from src.core.config import get_settings
from src.core.files import atomic_write
from src.ingestion.figures.om_html import image_file, read_figures, read_icons
from src.ingestion.source_paths import artifact_path

APP_DIR = Path(__file__).resolve().parents[1]

API = "https://omapi.vinfastauto.com/fe/v1/menu"
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
DELAY_SECONDS = 1.0
IMAGE_DELAY_SECONDS = 0.2  # Ảnh tĩnh trên CDN, nhiều file nhỏ


def fetch(car: str, version: str, chapter: int) -> dict:
    name = urllib.parse.quote_plus(car)
    params = f"lang=vi&country=vn&content=chapter&chapter={chapter}"
    query = f"carModel={name}&version={version}&{params}"
    request = urllib.request.Request(f"{API}?{query}", headers=HEADERS)
    with urllib.request.urlopen(request, timeout=40) as response:
        data = json.load(response)
    if not data.get("success") or not data.get("data"):
        raise ValueError(f"API không trả nội dung cho mục {chapter}")
    return data


def children(menu: dict) -> Iterator[tuple[dict, dict]]:
    """(chương, mục) theo thứ tự của sách."""
    for parent in menu["data"]:
        for child in parent.get("childs") or []:
            yield parent, child


def section(data: dict, chapter: int) -> tuple[str, str, str]:
    """(tên chương, tên mục, html) của một mục; html rỗng nếu mục trống ở nguồn."""
    for parent, child in children(data):
        if child["id"] == chapter:
            return parent["name"], child["name"], child.get("html") or ""
    raise ValueError(f"Response không có mục {chapter}")


def bundle(cache: Path, menu: dict, out: Path) -> int:
    parts = []
    for _, child in children(menu):
        data = json.loads((cache / f"{child['id']}.json").read_text(encoding="utf-8"))
        chapter, title, body = section(data, child["id"])
        if not body:
            print(f"mục {child['id']} trống ở nguồn, bỏ qua: {title}", file=sys.stderr)
            continue
        names = f'data-chapter="{html.escape(chapter)}" data-title="{html.escape(title)}"'
        parts.append(f'<article data-id="{child["id"]}" {names}>\n{body}\n</article>\n')
    atomic_write(out, "".join(parts))
    return len(parts)


def _cached(path: Path, car: str, version: str, chapter: int) -> dict:
    """Đọc mục đã tải; chưa có thì tải rồi ghi atomic để lần chạy bị ngắt không để lại file dở."""
    if not path.exists():
        time.sleep(DELAY_SECONDS)
        atomic_write(path, json.dumps(fetch(car, version, chapter)))
    return json.loads(path.read_text(encoding="utf-8"))


def download_images(html_path: Path, folder: Path) -> tuple[int, int]:
    """Tải ảnh của các hình, bảng chú giải và icon trong câu; trả (số ảnh mới, số ảnh lỗi)."""
    text = html_path.read_text(encoding="utf-8")
    urls = []
    for figure in read_figures(text):
        urls += [figure.url, *(row.badge_url for row in figure.legend)]
    urls += read_icons(text).values()
    folder.mkdir(parents=True, exist_ok=True)
    new = failed = 0
    for url in dict.fromkeys(urls):
        target = folder / image_file(url)
        if target.exists():
            continue
        time.sleep(IMAGE_DELAY_SECONDS)
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=HEADERS), timeout=40
            ) as r:
                atomic_write(target, r.read())
            new += 1
        except (OSError, ValueError) as exc:  # URLError, hết giờ đọc; ValueError: URL sai dạng
            failed += 1
            print(f"lỗi tải ảnh {url}: {exc}", file=sys.stderr)
    return new, failed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--car")
    parser.add_argument("--version")
    parser.add_argument("--chapter", type=int)
    parser.add_argument("--doc-id", required=True)
    parser.add_argument("--images-only", action="store_true", help="Chỉ tải ảnh cho file đã gộp")
    args = parser.parse_args()
    data_dir = get_settings().data_dir
    raw = (data_dir if data_dir.is_absolute() else APP_DIR / data_dir) / "raw"
    html_path = artifact_path(raw, args.doc_id, "html", "manual")
    images = html_path.parent / args.doc_id / "images"  # figures._html_figures đọc cạnh file HTML
    if args.images_only:
        if not html_path.is_file():
            print(f"chưa có {html_path.name}; chạy fetch_om đầy đủ trước", file=sys.stderr)
            return 1
        new, failed = download_images(html_path, images)
        print(f"tải {new} ảnh mới, lỗi {failed}")
        return 1 if failed else 0
    if not (args.car and args.version and args.chapter):
        parser.error("cần --car, --version, --chapter (hoặc --images-only)")
    cache = raw / "manuals" / "api" / args.doc_id
    cache.mkdir(parents=True, exist_ok=True)
    try:
        menu = _cached(cache / "menu.json", args.car, args.version, args.chapter)
        for _, child in children(menu):
            _cached(cache / f"{child['id']}.json", args.car, args.version, child["id"])
    except (urllib.error.URLError, ValueError) as exc:
        print(f"lỗi tải: {exc}", file=sys.stderr)
        return 1
    html_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"gộp {bundle(cache, menu, html_path)} mục → {html_path}")
    new, failed = download_images(html_path, images)
    print(f"tải {new} ảnh mới, lỗi {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
