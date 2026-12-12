"""Discover warranty-book PDF anchors on official VinFast landing pages."""

import copy
import hashlib
import re
import time
import unicodedata
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import Request, urlopen

from scripts.scape.warranty.schema import WarrantyManifest, is_warranty_pdf

MAX_HTML_BYTES = 10_000_000
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 " "Chrome/131.0.0.0 Safari/537.36"


def _plain(text: str) -> str:
    text = text.casefold().replace("đ", "d")
    return "".join(
        char for char in unicodedata.normalize("NFD", text) if not unicodedata.combining(char)
    )


class WarrantyLinks(HTMLParser):
    def __init__(self, page_uri: str):
        super().__init__(convert_charrefs=True)
        self.page_uri = page_uri
        self.links: dict[str, str] = {}
        self.anchor: tuple[str, list[str]] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.anchor = (dict(attrs).get("href") or "", [])

    def handle_data(self, text):
        if self.anchor is not None:
            self.anchor[1].append(text)

    def handle_endtag(self, tag):
        if tag != "a" or self.anchor is None:
            return
        href, text = self.anchor
        self.anchor = None
        title = " ".join("".join(text).split())
        if not re.match(r"^so bao hanh\b", _plain(title)):
            return
        uri = quote(urljoin(self.page_uri, href), safe=":/?=&%#")
        uri = urlsplit(uri)._replace(fragment="").geturl()
        if is_warranty_pdf(uri):
            self.links.setdefault(uri, title)


def parse_links(page_uri: str, content: str) -> dict[str, str]:
    parser = WarrantyLinks(page_uri)
    parser.feed(content)
    parser.close()
    if not parser.links:
        raise ValueError(
            "No warranty PDF links found; inspect the page before updating the catalog"
        )
    return parser.links


def fetch_page(uri: str) -> str:
    """Read landing-page HTML, retaining an explicit fallback for HTTP 403."""
    last_error = None
    for attempt in range(3):
        try:
            request = Request(
                uri,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "vi-VN,vi;q=0.9",
                },
            )
            with urlopen(request, timeout=45) as response:
                final = urlsplit(response.geturl())
                if final.scheme != "https" or final.hostname != "vinfastauto.com":
                    raise ValueError("Landing page redirected outside official VinFast host")
                content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                if content_type.strip() not in {"text/html", "application/xhtml+xml"}:
                    raise ValueError("Landing page did not return HTML")
                data = response.read(MAX_HTML_BYTES + 1)
                if len(data) > MAX_HTML_BYTES:
                    raise ValueError("Landing page exceeds size limit")
                return data.decode("utf-8-sig")
        except HTTPError as exc:
            if exc.code == 403:
                raise ValueError(
                    "HTTP 403: save the landing page as HTML and use discover "
                    "--html-file PATH --vehicle-group GROUP"
                ) from exc
            last_error = exc
        except (OSError, ValueError) as exc:
            last_error = exc
        if attempt < 2:
            time.sleep(1 + 2 * attempt)
    raise ValueError(f"Landing-page request failed after 3 attempts: {last_error}")


def update_catalog(payload: dict, page: dict, content: str) -> tuple[dict, int]:
    links = parse_links(page["url"], content)
    updated = copy.deepcopy(payload)
    metadata = updated["discovery"]["documents"]
    by_url = {source["source_uri"]: source for source in updated["sources"]}
    seen = datetime.now(UTC).isoformat()
    for meta in metadata.values():
        if page["url"] in meta["source_pages"]:
            meta["listed"] = False
    for uri, title in links.items():
        source = by_url.get(uri)
        if source is None:
            name = re.sub(r"^sổ\s+bảo\s+hành\s*", "", title, flags=re.I).strip()
            slug = re.sub(r"[^a-z0-9]+", "-", _plain(name)).strip("-")[:38] or "book"
            identity = f"{slug}-warranty-book-{hashlib.sha256(uri.encode()).hexdigest()[:10]}"
            source = {
                "doc_id": identity,
                "title": title,
                "source_uri": uri,
                "format": "pdf",
                "doc_type": "warranty_policy",
                "model": None if page["vehicle_group"] == "motorcycles" else name,
                "language": "vi",
                "effective_date": None,
                "checksum_sha256": None,
                "retrieved_at": None,
                "license_note": "Sổ bảo hành PDF công khai từ website chính thức VinFast.",
            }
            updated["sources"].append(source)
            by_url[uri] = source
            metadata[identity] = {
                "vehicle_group": page["vehicle_group"],
                "source_pages": [],
                "title": title,
                "listed": True,
                "status": "discovered",
            }
        meta = metadata[source["doc_id"]]
        if meta["vehicle_group"] != page["vehicle_group"]:
            raise ValueError("The same PDF is listed under conflicting vehicle groups; inspect it")
        if page["url"] not in meta["source_pages"]:
            meta["source_pages"].append(page["url"])
        meta.update(title=title, listed=True, last_seen_at=seen)
        if page["vehicle_group"] == "motorcycles":
            meta["applicability_text"] = title
    updated["discovery"]["discovered_at"] = seen
    WarrantyManifest.model_validate(updated)
    return updated, len(links)
