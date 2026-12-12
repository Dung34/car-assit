"""CLI: cào trang xe trên vinfastvn.vn thành các mục nội dung có cấu trúc.

Chạy từ thư mục gốc repo:
    python -m scripts.scrape vinfastvn --list-urls
    python -m scripts.scrape vinfastvn                         # Tự lấy danh sách rồi cào
    python -m scripts.scrape vinfastvn https://vinfastvn.vn/vinfast-vf-9/
    python -m scripts.scrape vinfastvn URL1 URL2 --out path/output

Kiểm tra robots.txt trước khi tải và nghỉ giữa các trang. Script lấy phần chữ, bảng giá,
chương trình khuyến mại, bảng thông số và link ảnh thông số (chưa OCR).
Site này không phải kênh chính thức của VinFast; giá và thông số phải đối chiếu trước khi dùng.
Mỗi trang lưu HTML và Markdown tại DATA_DIR/raw/vinfastvn/vinfastvn-<slug>.*.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

from src.core.config import get_settings
from src.ingestion.export import _atomic_write

SITE = "https://vinfastvn.vn"
PRODUCTS_API = f"{SITE}/wp-json/wc/store/v1/products"
USER_AGENT = "Team4.1-Scraper/1.0"
TIMEOUT = 30
DELAY_SECONDS = 2
MIN_PARAGRAPH_CHARS = 80

SECTIONS = {
    "Tổng Quan": "tong_quan",
    "Ngoại Thất": "ngoai_that",
    "Nội Thất": "noi_that",
    "An Toàn": "an_toan",
    "Vận Hành": "van_hanh",
    "Thông Số": "thong_so",
}
SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "form", "select"}
BLOCK_TAGS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "section", "br", "table"}
CAPTION = re.compile(r"^(Hình ảnh xe|Sản phẩm xe ô tô|Nội thất xe ô tô)", re.I)
SALES = re.compile(
    r"hotline|liên hệ ngay|đặt cọc|nhận báo giá|bảng giá trên là|tính phí lăn bánh|"
    r"tính lãi trả góp|siêu ưu đãi|giảm tối đa",
    re.I,
)


def _expand_table(rows: list[list[tuple[str, int, int]]]) -> list[list[str]]:
    """Trải ô gộp để giữ đúng cột phiên bản và nhãn thông số khi xuất Markdown."""
    result: list[list[str]] = []
    pending: dict[int, tuple[str, int]] = {}
    for index, row in enumerate(rows):
        cells = {column: text for column, (text, _) in pending.items()}
        pending = {column: (text, left - 1) for column, (text, left) in pending.items() if left > 1}
        column = 0
        for text, rowspan, colspan in row:
            while column in cells:
                column += 1
            rowspan = rowspan or len(rows) - index
            for _ in range(colspan):
                cells[column] = text
                if rowspan > 1:
                    pending[column] = text, rowspan - 1
                column += 1
        if cells:
            result.append([cells.get(column, "") for column in range(max(cells) + 1)])
    return result


def _markdown_table(rows: list[list[str]]) -> str:
    width = max(map(len, rows))
    lines = []
    for row in rows:
        cells = [cell.replace("|", r"\|") for cell in row] + [""] * (width - len(row))
        lines.append("| " + " | ".join(cells) + " |")
    lines.insert(1, "| " + " | ".join(["---"] * width) + " |")
    return "\n".join(lines)


class CarPage(HTMLParser):
    """Gom nội dung theo mục, khuyến mại và bảng thông số trong vùng sản phẩm."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.sections: dict[str, dict] = {
            key: {"paragraphs": [], "images": [], "tables": []} for key in SECTIONS.values()
        }
        self.prices: list[list[str]] = []
        self.price_notes: list[str] = []
        self._price_notes_pending = False
        self.promotions: list[str] = []
        self.current: str | None = None
        self._section_depth = 0
        self._calculator_depth = 0
        self._promo_depth = 0
        self._skip = 0
        self._table = 0
        self._table_section: str | None = None
        self._table_rows: list[list[tuple[str, int, int]]] = []
        self._text: list[str] = []
        self._heading: str | None = None
        self._cell: list[str] | None = None
        self._cell_span = (1, 1)
        self._row: list[tuple[str, int, int]] | None = None

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self._text)).strip()
        self._text = []
        if not text:
            return
        if self._promo_depth:
            plain = text.lstrip("📞☎ ").casefold()
            if (
                not self._heading
                and not self._table
                and not plain.startswith(("liên hệ ngay", "đặt cọc ngay"))
                and not re.fullmatch(r"[\d\s.+()-]+", text)
                and text not in self.promotions
            ):
                self.promotions.append(text)
        elif self._heading == "h2":
            section = next(
                (
                    key
                    for title, key in SECTIONS.items()
                    if text.casefold().startswith(title.casefold())
                ),
                None,
            )
            if section is not None or not self._section_depth:
                self.current = section
            elif self.current and self._keep(text):
                paragraphs = self.sections[self.current]["paragraphs"]
                if text not in paragraphs:
                    paragraphs.append(text)
        elif self._price_notes_pending and not self._table and not self._heading:
            if re.match(r"^(?:Giá (?:trên|xe)|\(\*\)\s*Mức giá)", text, re.I):
                if text not in self.price_notes:
                    self.price_notes.append(text)
            else:
                self._price_notes_pending = False
        elif self.current and not self._table and self._keep(text):
            paragraphs = self.sections[self.current]["paragraphs"]
            if text not in paragraphs:
                paragraphs.append(text)

    def _keep(self, text: str) -> bool:
        if CAPTION.match(text) or SALES.search(text):
            return False
        return (
            self._section_depth > 0
            or self.current == "thong_so"
            or self._heading is not None
            or len(text) >= MIN_PARAGRAPH_CHARS
        )

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._calculator_depth:
            if tag == "div":
                self._calculator_depth += 1
            return
        if self._skip:
            if tag in SKIP_TAGS:
                self._skip += 1
            return
        if tag in SKIP_TAGS:
            self._flush()
            self._skip = 1
            return
        if tag in BLOCK_TAGS:
            if self._cell is not None:
                self._cell.append(" ")
            self._flush()
        found = dict(attrs)
        if tag == "div":
            classes = (found.get("class") or "").split()
            if "automotive_longvietweb" in classes:
                self._calculator_depth = 1
                return
            if self._section_depth:
                self._section_depth += 1
            elif "the-content-box" in classes and found.get("id") in self.sections:
                self.current = found["id"]
                self._section_depth = 1
            if self._promo_depth:
                self._promo_depth += 1
            elif "product-khuyen-mai-container" in classes:
                self._promo_depth = 1
        if tag in {"h1", "h2", "h3", "h4"}:
            self._price_notes_pending = False
            self._heading = tag
        elif tag == "table":
            self._table += 1
            if self._table == 1:
                self._table_section = (
                    self.current if self.current == "thong_so" or self._section_depth else None
                )
                self._table_rows = []
        elif tag == "tr" and self._table == 1:
            self._row = []
        elif tag in {"td", "th"} and self._table == 1:
            self._cell = []
            self._cell_span = (
                max(0, int(found.get("rowspan") or "1")),
                max(1, int(found.get("colspan") or "1")),
            )
        elif tag == "img" and self.current and not self._skip:
            url = found.get("data-src") or found.get("src") or ""
            url = SITE + url if url.startswith("/") else url
            section = self.sections[self.current]
            # Đầu mục Tổng quan là banner khuyến mãi, chưa phải ảnh nội dung.
            started = self.current != "tong_quan" or section["paragraphs"]
            if (
                started
                and "/wp-content/uploads/" in url
                and not url.endswith(".svg")
                and url not in section["images"]
            ):
                section["images"].append(url)

    def handle_endtag(self, tag: str) -> None:
        if self._calculator_depth:
            if tag == "div":
                self._calculator_depth -= 1
            return
        if self._skip:
            if tag in SKIP_TAGS:
                self._skip -= 1
            return
        if tag in BLOCK_TAGS:
            if self._cell is not None:
                self._cell.append(" ")
            self._flush()
        if tag == "div":
            if self._section_depth:
                self._section_depth -= 1
                if not self._section_depth:
                    self.current = None
            if self._promo_depth:
                self._promo_depth -= 1
        if tag == self._heading:
            self._heading = None
        elif tag == "table" and self._table:
            if self._table == 1 and self._table_section and self._table_rows:
                self.sections[self._table_section]["tables"].append(_expand_table(self._table_rows))
            self._table -= 1
        elif tag in {"td", "th"} and self._cell is not None and self._row is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            self._row.append((text, *self._cell_span))
            self._cell = None
        elif tag == "tr" and self._row:
            row = [cell[0] for cell in self._row]
            if self._table_section:
                self._table_rows.append(self._row)
            elif len(row) == 3 and "VND" in row[1]:
                self.prices.append(row)
                self._price_notes_pending = True
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._skip or self._calculator_depth:
            return
        if self._cell is not None:
            self._cell.append(data)
        self._text.append(data)


def page_slug(url: str) -> str:
    """Kiểm tra URL thuộc site và trả slug trang."""
    parts = urlsplit(url)
    slug = parts.path.strip("/")
    if (
        parts.scheme != "https"
        or parts.hostname != "vinfastvn.vn"
        or not re.fullmatch(r"[a-z0-9-]+", slug)
    ):
        raise ValueError(f"URL không phải trang xe của {SITE}: {url}")
    return slug


def fetch(url: str) -> bytes:
    request = Request(quote(url, safe=":/?=&%"), headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=TIMEOUT) as response:
        return response.read()


def load_robots() -> RobotFileParser:
    robots = RobotFileParser()
    robots.parse(fetch(f"{SITE}/robots.txt").decode("utf-8").splitlines())
    return robots


def discover_urls(robots: RobotFileParser) -> list[str]:
    """Lấy permalink sản phẩm từ WooCommerce Store API, đọc đủ các trang."""
    urls: list[str] = []
    page, total_pages = 1, 1
    while page <= total_pages:
        url = f"{PRODUCTS_API}?per_page=100&page={page}"
        if not robots.can_fetch(USER_AGENT, url):
            raise ValueError(f"robots.txt không cho phép {url}")
        if page > 1:
            time.sleep(DELAY_SECONDS)
        request = Request(url, headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=TIMEOUT) as response:
            products = json.loads(response.read())
            total_pages = int(response.headers.get("X-WP-TotalPages", "0"))
        if not isinstance(products, list) or total_pages < page:
            raise ValueError("API sản phẩm không trả danh sách hoặc thiếu tổng số trang hợp lệ")
        for product in products:
            if not isinstance(product, dict) or not isinstance(product.get("permalink"), str):
                raise ValueError("API sản phẩm có mục thiếu permalink hợp lệ")
            slug = page_slug(product["permalink"])
            urls.append(f"{SITE}/{slug}/")
        page += 1
    if not urls:
        raise ValueError("không tìm thấy URL xe nào từ API sản phẩm")
    return list(dict.fromkeys(urls))


def parse_page(url: str, raw: bytes) -> dict:
    html = raw.decode("utf-8")
    parser = CarPage()
    parser.feed(html)
    parser.close()
    if not (
        parser.prices
        or parser.promotions
        or parser.sections["thong_so"]["images"]
        or any(section["paragraphs"] or section["tables"] for section in parser.sections.values())
    ):
        raise ValueError(f"không thấy mục nội dung nào trong {url}")
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    modified = re.search(r'"dateModified":"([^"]+)"', html)
    return {
        "source_uri": url,
        "title": unescape(title.group(1)).strip() if title else None,
        "page_date_modified": modified.group(1) if modified else None,
        "retrieved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "checksum_sha256": hashlib.sha256(raw).hexdigest(),
        "official_vinfast_domain": False,
        "promotions": parser.promotions,
        "price_notes": parser.price_notes,
        "prices": [
            {"version": name, "list_price": listed, "promo_price": promo}
            for name, listed, promo in parser.prices
        ],
        "sections": parser.sections,
    }


def to_markdown(page: dict) -> str:
    titles = {key: title for title, key in SECTIONS.items()}
    lines = [f"# {page['title']}", "", f"Nguồn: {page['source_uri']}"]
    if page["prices"]:
        rows = [["Phiên bản", "Giá niêm yết", "Giá ưu đãi"]] + [
            [price["version"], price["list_price"], price["promo_price"]]
            for price in page["prices"]
        ]
        lines += ["", "## Bảng giá", "", _markdown_table(rows)]
        if page["price_notes"]:
            lines += ["", "\n\n".join(page["price_notes"])]
    if page["promotions"]:
        lines += ["", "## Chương trình khuyến mại", ""]
        lines += [f"- {item}" for item in page["promotions"]]
    for key, section in page["sections"].items():
        images = section["images"] if key == "thong_so" else []
        if section["paragraphs"] or section["tables"] or images:
            lines += ["", f"## {titles[key]}"]
            if section["paragraphs"]:
                lines += ["", "\n\n".join(section["paragraphs"])]
            for table in section["tables"]:
                lines += ["", _markdown_table(table)]
            if images:
                lines += ["", "Ảnh thông số từ nguồn (chưa OCR):", ""]
                lines += [
                    f"![Thông số kỹ thuật {index}]({url})" for index, url in enumerate(images, 1)
                ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Console Windows mặc định không in được tiếng Việt.
    sys.stderr.reconfigure(encoding="utf-8")
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("urls", nargs="*", help="URL xe; bỏ trống để tự lấy từ API sản phẩm")
    parser.add_argument(
        "--list-urls",
        action="store_true",
        help="Chỉ xuất danh sách URL xe, không tải từng trang xe",
    )
    parser.add_argument(
        "--out", type=Path, default=settings.data_dir / "processed" / "vinfast_cars"
    )
    args = parser.parse_args(argv)
    if args.list_urls and args.urls:
        parser.error("--list-urls tự lấy URL từ API, không dùng cùng URL nhập tay")

    try:
        slugs = [page_slug(url) for url in args.urls]
        robots = load_robots()
        urls = args.urls or discover_urls(robots)
        if not args.urls:
            slugs = [page_slug(url) for url in urls]
    except (OSError, URLError, ValueError) as e:
        print(f"không thể bắt đầu cào: {e}", file=sys.stderr)
        return 1

    if not args.urls:
        args.out.mkdir(parents=True, exist_ok=True)
        _atomic_write(
            args.out / "car_urls.json", json.dumps(urls, ensure_ascii=False, indent=2) + "\n"
        )
    if args.list_urls:
        print(json.dumps(urls, ensure_ascii=False, indent=2))
        return 0

    raw_dir = settings.data_dir / "raw" / "vinfastvn"
    raw_dir.mkdir(parents=True, exist_ok=True)
    for index, (url, slug) in enumerate(zip(urls, slugs, strict=True)):
        if not robots.can_fetch(USER_AGENT, url):
            print(f"robots.txt không cho phép {url}; dừng lại", file=sys.stderr)
            return 1
        if index or not args.urls:
            time.sleep(DELAY_SECONDS)
        try:
            raw = fetch(url)
            page = parse_page(url, raw)
        except (OSError, URLError, ValueError) as e:
            print(f"không cào được {url}: {e}; dừng lại", file=sys.stderr)
            return 1
        output = args.out / slug
        output.mkdir(parents=True, exist_ok=True)
        markdown = to_markdown(page)
        markdown_path = raw_dir / f"vinfastvn-{slug}.md"
        _atomic_write(raw_dir / f"vinfastvn-{slug}.html", raw.decode("utf-8"))
        _atomic_write(markdown_path, markdown)
        _atomic_write(output / "sections.json", json.dumps(page, ensure_ascii=False, indent=2))
        _atomic_write(output / "sections.md", markdown)
        counts = {key: len(item["paragraphs"]) for key, item in page["sections"].items()}
        images = sum(len(item["images"]) for item in page["sections"].values())
        tables = sum(len(item["tables"]) for item in page["sections"].values())
        print(
            f"{slug}: {counts}, {len(page['prices'])} phiên bản, "
            f"{len(page['promotions'])} dòng khuyến mại, "
            f"{tables} bảng nội dung, {images} ảnh chưa đọc"
        )
        print(f"Markdown: {markdown_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
