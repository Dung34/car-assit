"""HTTP belongs to collection; downloads remain bounded, checked and atomic."""

import io

import pytest

from scripts.scape.common.http import download_source


class DownloadResponse(io.BytesIO):
    def geturl(self):
        return "https://example.test/manual.md"


def test_download_checksum_and_atomic_replacement(
    tmp_path, markdown_file, make_document, monkeypatch
):
    payload = markdown_file.read_bytes()
    document = make_document(markdown_file, source_uri="https://example.test/manual.md")
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen", lambda *a, **kw: DownloadResponse(payload)
    )
    destination = tmp_path / "raw" / "manual.md"
    download_source(
        document.source_uri,
        destination,
        expected_checksum=document.checksum_sha256,
        file_format=document.format,
    )
    assert destination.read_bytes() == payload
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen", lambda *a, **kw: DownloadResponse(b"wrong content")
    )
    with pytest.raises(ValueError, match="checksum"):
        download_source(
            document.source_uri,
            destination,
            expected_checksum=document.checksum_sha256,
            file_format=document.format,
        )
    assert destination.read_bytes() == payload
    assert list(destination.parent.iterdir()) == [destination]


def test_download_limits_and_disallowed_scheme(tmp_path, markdown_file, make_document, monkeypatch):
    document = make_document(markdown_file, source_uri="https://example.test/manual.md")
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen", lambda *a, **kw: DownloadResponse(b"a" * 20)
    )
    destination = tmp_path / "download.md"
    with pytest.raises(ValueError, match="size limit"):
        download_source(document.source_uri, destination, max_bytes=10)
    assert not destination.exists()
    with pytest.raises(ValueError, match="HTTP"):
        download_source("file:///etc/passwd", destination)
