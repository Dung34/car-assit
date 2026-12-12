"""Download a manifest source atomically, verifying its expected checksum."""

import hashlib
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class DownloadResult:
    checksum_sha256: str
    retrieved_at: str
    bytes: int
    final_uri: str


def is_vinfast_url(uri: str) -> bool:
    url = urlsplit(uri)
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        return False
    host = url.hostname.lower()
    return (
        host == "vinfastauto.com"
        or host.endswith(".vinfastauto.com")
        or (host == "storage.googleapis.com" and url.path.startswith("/vinfast-data-01/"))
    )


def download_source(
    source_uri: str,
    destination: Path,
    *,
    expected_checksum: str | None = None,
    file_format: str | None = None,
    allowed_url: Callable[[str], bool] | None = None,
    expected_content_type: str | None = None,
    timeout: float = 45,
    max_bytes: int = 100_000_000,
) -> DownloadResult:
    """Download atomically; collectors may populate a checksum on the first download."""
    url = urlsplit(source_uri)
    if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
        raise ValueError("Manifest download requires a public HTTP(S) source_uri")
    if allowed_url is not None and not allowed_url(source_uri):
        raise ValueError("source_uri is not an approved VinFast URL")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
            temporary = output.name
            digest = hashlib.sha256()
            size = 0
            headers = {"User-Agent": "Team4.1-Ingestion/1.0"}
            if url.hostname == "om.vinfastauto.com":
                headers = {
                    "User-Agent": (
                        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                        "Chrome/131.0.0.0 Safari/537.36"
                    ),
                    "Referer": "https://om.vinfastauto.com/",
                }
            request = Request(source_uri, headers=headers)
            with urlopen(request, timeout=timeout) as response:
                if expected_content_type is not None:
                    content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip()
                    if content_type.lower() != expected_content_type:
                        raise ValueError(f"Expected {expected_content_type} response")
                final_uri = response.geturl()
                if urlsplit(final_uri).scheme not in {"http", "https"}:
                    raise ValueError("Download redirected to a non-HTTP(S) URL")
                if allowed_url is not None and not allowed_url(final_uri):
                    raise ValueError("Download redirected outside approved domains")
                while block := response.read(64 * 1024):
                    size += len(block)
                    if size > max_bytes:
                        raise ValueError("Source exceeds download size limit")
                    digest.update(block)
                    output.write(block)
        if not size:
            raise ValueError("Downloaded file is empty")
        if file_format == "pdf":
            with Path(temporary).open("rb") as downloaded:
                if downloaded.read(5) != b"%PDF-":
                    raise ValueError("Response is not a PDF")
        elif file_format == "markdown":
            Path(temporary).read_text(encoding="utf-8")
        checksum = digest.hexdigest()
        if expected_checksum is not None and checksum != expected_checksum:
            raise ValueError("Downloaded checksum mismatch; register a new document version")
        os.replace(temporary, destination)
        temporary = None
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)
    return DownloadResult(checksum, datetime.now(UTC).isoformat(), size, final_uri)
