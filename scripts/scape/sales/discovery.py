"""Read policy pages and retain category, vehicle group and archive-year context."""

import copy
import hashlib
import re
import unicodedata
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import Request, urlopen

from scripts.scape.sales.schema import (
    ROOT_URL,
    SalesManifest,
    is_sales_page,
    is_sales_pdf,
)
from scripts.scape.sales.schema import (
    sales_page_scope as page_scope,
)

MAX_HTML_BYTES = 10_000_000
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 " "Chrome/131.0.0.0 Safari/537.36"


def _get_page(url: str) -> str:
    if not is_sales_page(url):
        raise ValueError(f"Rejected page URL: {url}")
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
            "Referer": "https://vinfastauto.com/vn_vi/",
        },
    )
    try:
        with urlopen(request, timeout=45) as response:
            if not is_sales_page(response.geturl()):
                raise ValueError(f"Page redirect left approved domains: {url}")
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type not in {"text/html", "application/xhtml+xml"}:
                raise ValueError(f"Expected HTML page, got {content_type or 'unknown'}: {url}")
            data = response.read(MAX_HTML_BYTES + 1)
            if len(data) > MAX_HTML_BYTES:
                raise ValueError(f"HTML page exceeds {MAX_HTML_BYTES} bytes: {url}")
            encoding = response.headers.get_content_charset() or "utf-8"
    except HTTPError as exc:
        if exc.code == 403:
            raise ValueError(
                "HTTP 403: website rejected this automated request. "
                "Open the year page in a browser, save it as HTML Only, then run "
                "discover --html-file <saved.html>"
            ) from exc
        raise
    return data.decode(encoding, errors="replace")


def _read_saved_page(path: Path) -> str:
    if not path.is_file():
        raise ValueError(f"Saved HTML file does not exist: {path}")
    with path.open("rb") as saved:
        data = saved.read(MAX_HTML_BYTES + 1)
    if len(data) > MAX_HTML_BYTES:
        raise ValueError(f"Saved HTML exceeds {MAX_HTML_BYTES} bytes: {path}")
    return data.decode("utf-8-sig", errors="replace")


def _get_browser_page(url: str, *, headed: bool) -> str:
    """Read the rendered page with the locally installed Google Chrome."""
    if not is_sales_page(url):
        raise ValueError(f"Rejected page URL: {url}")
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ValueError(
            "Playwright is not installed; run: uv pip install --python .venv/bin/python playwright"
        ) from exc
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=not headed)
            try:
                context = browser.new_context(locale="vi-VN")
                page = context.new_page()
                response = page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                if response is not None and response.status == 403:
                    raise ValueError(f"Chrome also received HTTP 403: {url}")
                if not is_sales_page(page.url):
                    raise ValueError(f"Browser redirected outside approved domains: {page.url}")
                page.locator("a").filter(
                    has_text=re.compile(r"xem\s+trước", flags=re.IGNORECASE)
                ).first.wait_for(state="attached", timeout=20_000)
                html = page.content()
                if len(html.encode("utf-8")) > MAX_HTML_BYTES:
                    raise ValueError(f"Rendered HTML exceeds {MAX_HTML_BYTES} bytes: {url}")
                return html
            finally:
                browser.close()
    except PlaywrightError as exc:
        raise ValueError(
            f"Chrome could not load PDF preview links at {url}: {exc}. "
            "If Chrome requires a visible window, add --headed; "
            "otherwise use --html-file with a page saved from your browser."
        ) from exc


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return "".join(char for char in text if not unicodedata.combining(char))


def normalize_url(page: str, href: str) -> str:
    uri = quote(urljoin(page, href), safe=":/?=&%#")
    return urlsplit(uri)._replace(fragment="").geturl()


class PolicyPage(HTMLParser):
    """Track semantic headings; document title years never change the archive context."""

    def __init__(self, uri: str, fallback: tuple[str, int] | None = None):
        super().__init__(convert_charrefs=True)
        self.uri = uri
        self.group, self.year = page_scope(uri)
        if fallback and self.group is None:
            self.group, self.year = fallback
        self.active = self.group is not None
        self.title = ""
        self.heading: str | None = None
        self.heading_parts: list[str] = []
        self.anchor: dict | None = None
        self.records: list[dict] = []
        self.pages: set[str] = set()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.heading, self.heading_parts = tag, []
        if tag == "a":
            self.anchor = {
                "href": values.get("href") or "",
                "parts": [],
                "label": values.get("aria-label") or values.get("title") or "",
            }

    def handle_data(self, text):
        if self.heading:
            self.heading_parts.append(text)
        if self.anchor is not None:
            self.anchor["parts"].append(text)

    def _heading(self, text: str) -> None:
        plain = _plain(text)
        if plain == "chinh sach ban hang":
            self.active = True
            self.title = ""
        elif plain in {"hop dong mau", "thong tin trai phieu", "khuyen mai", "bao cao tai chinh"}:
            self.active = False
            self.group, self.year, self.title = None, None, ""
        elif plain in {"cho xe o to", "xe o to", "cho xe may dien", "xe may dien"}:
            self.group = "motorcycles" if "may dien" in plain else "cars"
            self.year, self.title = None, ""
        elif re.fullmatch(r"nam\s+20\d{2}", plain):
            self.year, self.title = int(plain.split()[-1]), ""
        elif self.active:
            self.title = text

    def handle_endtag(self, tag):
        if tag == self.heading:
            self._heading(" ".join("".join(self.heading_parts).split()))
            self.heading = None
        if tag != "a" or self.anchor is None:
            return
        anchor, self.anchor = self.anchor, None
        if not anchor["href"]:
            return
        uri = normalize_url(self.uri, anchor["href"])
        if is_sales_page(uri):
            group, year = page_scope(uri)
            path = urlsplit(uri).path.rstrip("/")
            if group is not None or path == urlsplit(ROOT_URL).path:
                self.pages.add(uri)
        if not (self.active and self.group and self.year and self.title and is_sales_pdf(uri)):
            return
        label = _plain(" ".join(anchor["parts"]) + " " + anchor["label"])
        if not re.search(r"xem\s+truoc|preview|tai\s+ve|download", label):
            return
        self.records.append(
            {
                "url": uri,
                "title": self.title,
                "vehicle_group": self.group,
                "archive_year": self.year,
                "source_page": self.uri,
            }
        )


def scan(
    payload: dict,
    years: list[int],
    groups: list[str],
    *,
    browser: bool = False,
    headed: bool = False,
    html_file: Path | None = None,
) -> tuple[list[dict], list[dict]]:
    root = payload["discovery"]["root_url"]
    queue = [root]
    if not html_file:
        # Existing page locations remain useful if the landing page changes its navigation.
        queue += [
            row["source_page"]
            for meta in payload["discovery"]["documents"].values()
            for row in meta["occurrences"]
            if row["vehicle_group"] in groups and row["archive_year"] in years
        ]
    visited, records, results = set(), [], []
    while queue:
        uri = queue.pop(0)
        if uri in visited:
            continue
        visited.add(uri)
        group, year = page_scope(uri)
        if group and (group not in groups or (year is not None and year not in years)):
            continue
        try:
            content = (
                _read_saved_page(html_file)
                if html_file
                else _get_browser_page(uri, headed=headed)
                if browser
                else _get_page(uri)
            )
            fallback = (
                (groups[0], years[0]) if html_file and len(groups) == len(years) == 1 else None
            )
            parser = PolicyPage(uri, fallback)
            parser.feed(content)
            parser.close()
            selected = [
                row
                for row in parser.records
                if row["vehicle_group"] in groups and row["archive_year"] in years
            ]
            records.extend(selected)
            results.append({"source_page": uri, "status": "read", "pdf_links": len(selected)})
            if not html_file:
                queue.extend(sorted(parser.pages - visited))
        except (OSError, ValueError) as exc:
            results.append({"source_page": uri, "status": "error", "error": str(exc)})
    return records, results


def _identity(row: dict) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", _plain(row["title"])).strip("-")[:38].rstrip("-")
    digest = hashlib.sha256(row["url"].encode()).hexdigest()[:10]
    return f"sales-{row['archive_year']}-{slug or 'document'}-{digest}"


def update_catalog(
    payload: dict, records: list[dict], pages: list[dict], years: list[int], groups: list[str]
) -> dict:
    updated = copy.deepcopy(payload)
    metadata = updated["discovery"]["documents"]
    by_url = {source["source_uri"]: source for source in updated["sources"]}
    requested = {(group, year) for group in groups for year in years}
    observed = {(row["vehicle_group"], row["archive_year"]) for row in records}
    blocked = set()
    for page in pages:
        if page["status"] == "error":
            group, year = page_scope(page["source_page"])
            blocked.update(
                scope
                for scope in requested
                if (group is None or scope[0] == group) and (year is None or scope[1] == year)
            )
    complete = observed - blocked
    for meta in metadata.values():
        for row in meta["occurrences"]:
            if (row["vehicle_group"], row["archive_year"]) in complete:
                row["listed"] = False
    seen = datetime.now(UTC).isoformat()
    for record in records:
        source = by_url.get(record["url"])
        if source is None:
            identity = _identity(record)
            source = {
                "doc_id": identity,
                "title": record["title"],
                "source_uri": record["url"],
                "format": "pdf",
                "doc_type": "sales_policy",
                "model": None,
                "language": "vi",
                "effective_date": None,
                "checksum_sha256": None,
                "retrieved_at": None,
                "license_note": "PDF chính sách bán hàng công khai trên website VinFast.",
            }
            updated["sources"].append(source)
            by_url[record["url"]] = source
            metadata[identity] = {"occurrences": [], "download_status": "discovered"}
        meta = metadata[source["doc_id"]]
        occurrence = next(
            (
                row
                for row in meta["occurrences"]
                if (row["vehicle_group"], row["archive_year"], row["source_page"])
                == (record["vehicle_group"], record["archive_year"], record["source_page"])
            ),
            None,
        )
        if occurrence is None:
            occurrence = {
                "vehicle_group": record["vehicle_group"],
                "archive_year": record["archive_year"],
                "source_page": record["source_page"],
                "source_title": record["title"],
            }
            meta["occurrences"].append(occurrence)
        occurrence.update(listed=True, source_title=record["title"])
        meta["last_seen_at"] = seen
    missing = requested - observed
    updated["discovery"]["last_run"] = {
        "action": "discover",
        "updated_at": seen,
        "pages": pages,
        "unique_pdf_urls": len({row["url"] for row in records}),
        "missing_scopes": [f"{group}/{year}" for group, year in sorted(missing)],
        "complete": not missing and not blocked,
    }
    SalesManifest.model_validate(updated)
    return updated
