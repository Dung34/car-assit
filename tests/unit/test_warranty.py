"""Synthetic warranty discovery/downloads; no network or database is required."""

import copy
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest
import yaml

from scripts import extract_warranty_policies
from scripts.scape.common.paths import source_path
from scripts.scape.inputs import load_manifest
from scripts.scape.warranty import cli as warranty
from scripts.scape.warranty import discovery
from scripts.scape.warranty.schema import WarrantyManifest, load_warranty_manifest
from scripts.scrape import main
from src.ingestion.parsers.pdf import PDFParser

PAGE = "https://vinfastauto.com/vn_vi/chinh-sach-bao-hanh-oto"
MOTORCYCLES = "https://vinfastauto.com/vn_vi/chinh-sach-bao-hanh-xe-may-dien"
BUSES = "https://vinfastauto.com/vn_vi/chinh-sach-bao-hanh-ebus"
URI = "https://static-cms-prod.vinfastauto.com/fx-car.pdf"


def book(identity="fx-car-warranty-book-vi", uri=URI):
    return {
        "doc_id": identity,
        "title": "Sổ bảo hành Synthetic Car",
        "source_uri": uri,
        "format": "pdf",
        "doc_type": "warranty_policy",
        "model": "Synthetic Car",
        "checksum_sha256": None,
        "retrieved_at": None,
        "effective_date": None,
    }


def catalog():
    source = book()
    return {
        "sources": [source],
        "discovery": {
            "pages": [
                {"vehicle_group": group, "url": page}
                for group, page in [("cars", PAGE), ("motorcycles", MOTORCYCLES), ("buses", BUSES)]
            ],
            "documents": {
                source["doc_id"]: {
                    "vehicle_group": "cars",
                    "source_pages": [PAGE],
                    "title": source["title"],
                    "listed": True,
                    "status": "discovered",
                }
            },
        },
    }


class Response(io.BytesIO):
    headers = {"Content-Type": "application/pdf"}

    def __init__(self, uri, content=None):
        super().__init__(content if content is not None else b"%PDF-1.4\n" + uri.encode())
        self.uri = uri

    def geturl(self):
        return self.uri


@pytest.fixture
def collector(tmp_path, monkeypatch):
    path = tmp_path / "manifest/warranty_books.yaml"
    path.parent.mkdir()
    path.write_text(yaml.safe_dump(catalog(), allow_unicode=True))
    other = path.with_name("sources.yaml")
    other.write_text("# unrelated sales policies\nsources: []\n")
    monkeypatch.setattr(warranty, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    calls = []

    def respond(request, **kwargs):
        calls.append(request.full_url)
        return Response(request.full_url)

    monkeypatch.setattr("scripts.scape.common.http.urlopen", respond)
    return SimpleNamespace(root=tmp_path, path=path, calls=calls)


def report(root):
    paths = sorted((root / "processed/warranty").glob("*/report.json"))
    return json.loads(paths[-1].read_text())


def test_raw_contains_only_pdf_and_combined_catalog_is_ingestable(collector, pdf_file, monkeypatch):
    payload = pdf_file.read_bytes()
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen",
        lambda request, **kw: Response(request.full_url, payload),
    )
    unrelated = collector.path.with_name("sources.yaml").read_bytes()
    assert main(["warranty", "collect"]) == 0
    (document,) = load_manifest(collector.path)
    path = source_path(collector.root / "raw", document)
    assert path == collector.root / "raw/warranty" / f"{document.doc_id}.pdf"
    assert path.read_bytes() == payload
    assert list(path.parent.iterdir()) == [path]
    assert len(PDFParser().parse(path, document).pages) == 3
    assert not (collector.root / "derived").exists()
    data = yaml.safe_load(collector.path.read_text())
    meta = data["discovery"]["documents"][document.doc_id]
    assert meta["bytes"] == len(payload)
    assert meta["final_uri"] == URI
    assert meta["status"] == "downloaded"
    assert collector.path.with_name("sources.yaml").read_bytes() == unrelated


def test_rerun_skips_download_and_preserves_acquisition_time(collector, monkeypatch):
    assert main(["warranty", "collect"]) == 0
    previous = load_manifest(collector.path)
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen",
        lambda *a, **kw: pytest.fail("Cached PDF must not be downloaded"),
    )
    assert main(["warranty", "collect"]) == 0
    assert load_manifest(collector.path) == previous
    assert report(collector.root)["counts"] == {"present": 1}


def test_changed_remote_keeps_existing_pdf_and_ready_source(collector, monkeypatch):
    assert main(["warranty", "collect"]) == 0
    (document,) = load_manifest(collector.path)
    path = source_path(collector.root / "raw", document)
    original = path.read_bytes()
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen",
        lambda request, **kw: Response(request.full_url, b"%PDF-1.4\nchanged"),
    )
    assert main(["warranty", "collect", "--refresh"]) == 1
    assert path.read_bytes() == original
    assert load_manifest(collector.path) == [document]
    assert report(collector.root)["counts"] == {"error": 1}


def test_local_mismatch_is_not_overwritten(collector):
    assert main(["warranty", "collect"]) == 0
    (document,) = load_manifest(collector.path)
    path = source_path(collector.root / "raw", document)
    path.write_bytes(b"locally changed")
    assert main(["warranty", "collect"]) == 1
    assert path.read_bytes() == b"locally changed"
    assert len(collector.calls) == 1


def test_dry_run_has_no_network_or_writes(collector):
    original = collector.path.read_bytes()
    assert main(["warranty", "collect", "--dry-run"]) == 0
    assert collector.calls == []
    assert collector.path.read_bytes() == original
    assert not (collector.root / "raw").exists()
    assert not (collector.root / "processed").exists()


def test_discovery_filters_manuals_images_and_deduplicates_urls():
    html = f"""<nav><a href="#books">Sổ bảo hành</a></nav>
        <a href="{URI}#view"><span>SỔ BẢO HÀNH</span> Synthetic Car</a>
        <a href="{URI}">Sổ bảo hành Synthetic Car</a>
        <a href="https://static-cms-prod.vinfastauto.com/manual.pdf">Hướng dẫn sử dụng</a>
        <a href="https://static-cms-prod.vinfastauto.com/image.jpg">Sổ bảo hành</a>
        <a href="https://example.com/foreign.pdf">Sổ bảo hành ngoài nguồn</a>
        <a href="/local.pdf?version=2&amp;lang=vi">Sổ bảo hành khác</a>"""
    links = discovery.parse_links(PAGE, html)
    assert list(links) == [URI, "https://vinfastauto.com/local.pdf?version=2&lang=vi"]
    assert links[URI] == "SỔ BẢO HÀNH Synthetic Car"


def test_discover_adds_pdf_without_resetting_existing_metadata(collector, monkeypatch):
    assert main(["warranty", "collect"]) == 0
    (document,) = load_manifest(collector.path)
    content = f'<a href="{URI}">Sổ bảo hành Synthetic Car</a>'
    content += '<a href="https://static-cms-prod.vinfastauto.com/new.pdf">Sổ bảo hành New Car</a>'
    monkeypatch.setattr(discovery, "fetch_page", lambda uri: content)
    assert main(["warranty", "discover", "--vehicle-group", "cars"]) == 0
    catalog_data = load_warranty_manifest(collector.path)
    assert len(catalog_data.sources) == 2
    assert load_manifest(collector.path) == [document]
    assert catalog_data.discovery.documents[document.doc_id].listed
    assert report(collector.root)["documents"][0]["pdf_links"] == 2


def test_removed_link_is_unlisted_without_deleting_source_or_file(collector, monkeypatch):
    assert main(["warranty", "collect"]) == 0
    (document,) = load_manifest(collector.path)
    raw = source_path(collector.root / "raw", document)
    monkeypatch.setattr(
        discovery,
        "fetch_page",
        lambda uri: '<a href="https://static-cms-prod.vinfastauto.com/new.pdf">Sổ bảo hành mới</a>',
    )
    assert main(["warranty", "discover", "--vehicle-group", "cars"]) == 0
    catalog_data = load_warranty_manifest(collector.path)
    assert not catalog_data.discovery.documents[document.doc_id].listed
    assert raw.is_file()
    assert load_manifest(collector.path) == [document]


def test_empty_or_failed_page_does_not_change_catalog(collector, monkeypatch):
    previous = collector.path.read_bytes()
    monkeypatch.setattr(discovery, "fetch_page", lambda uri: "<html>blocked</html>")
    assert main(["warranty", "discover", "--vehicle-group", "cars"]) == 1
    assert collector.path.read_bytes() == previous
    assert report(collector.root)["counts"] == {"error": 1}


def test_motorcycle_labels_keep_invoice_condition_without_inventing_model_or_effective_date(
    collector, tmp_path
):
    local = tmp_path / "page.html"
    local.write_text(
        '<a href="https://static-cms-prod.vinfastauto.com/Đổi-pin.pdf">'
        "Sổ bảo hành pin LFP — hóa đơn sau 15/08/2025</a>"
    )
    assert (
        main(["warranty", "discover", "--vehicle-group", "motorcycles", "--html-file", str(local)])
        == 0
    )
    data = yaml.safe_load(collector.path.read_text())
    source = data["sources"][-1]
    meta = data["discovery"]["documents"][source["doc_id"]]
    assert source["model"] is None
    assert source["effective_date"] is None
    assert "%C4%90" in source["source_uri"]
    assert "sau 15/08/2025" in meta["applicability_text"]


def test_partial_download_failure_continues_and_only_ready_source_is_ingestable(
    collector, monkeypatch
):
    data = yaml.safe_load(collector.path.read_text())
    second = book("fx-two-warranty-book-vi", URI.replace("fx-car", "fx-two"))
    data["sources"].append(second)
    data["discovery"]["documents"][second["doc_id"]] = copy.deepcopy(
        data["discovery"]["documents"][data["sources"][0]["doc_id"]]
    )
    collector.path.write_text(yaml.safe_dump(data))

    def respond(request, **kwargs):
        return Response(
            request.full_url, b"<html>error</html>" if request.full_url == URI else None
        )

    monkeypatch.setattr("scripts.scape.common.http.urlopen", respond)
    assert main(["warranty", "collect"]) == 1
    (ready,) = load_manifest(collector.path)
    assert ready.doc_id == second["doc_id"]
    assert report(collector.root)["counts"] == {"error": 1, "downloaded": 1}
    assert list((collector.root / "raw/warranty").glob("*.pdf")) == [
        source_path(collector.root / "raw", ready)
    ]


def test_download_filters_and_out_only_changes_report_path(collector):
    output = collector.root / "reports"
    assert main(["warranty", "collect", "--model", "Synthetic Car", "--out", str(output)]) == 0
    assert len(list(output.glob("*/report.json"))) == 1
    assert not (collector.root / "processed").exists()
    assert (collector.root / "raw/warranty/fx-car-warranty-book-vi.pdf").is_file()
    assert main(["warranty", "collect", "--vehicle-group", "buses", "--dry-run"]) == 1
    assert main(["warranty", "collect", "--doc-id", "missing", "--dry-run"]) == 1


def test_known_checksum_without_acquisition_time_is_downloaded_again(collector):
    data = yaml.safe_load(collector.path.read_text())
    payload = b"%PDF-1.4\n" + URI.encode()
    data["sources"][0]["checksum_sha256"] = hashlib.sha256(payload).hexdigest()
    collector.path.write_text(yaml.safe_dump(data))
    raw = collector.root / "raw/warranty/fx-car-warranty-book-vi.pdf"
    raw.parent.mkdir(parents=True)
    raw.write_bytes(payload)
    assert main(["warranty", "collect"]) == 0
    assert collector.calls == [URI]
    assert load_manifest(collector.path)[0].retrieved_at.utcoffset() is not None


@pytest.mark.parametrize(
    "mutation",
    [
        "unknown_source_field",
        "wrong_format",
        "unknown_page",
        "wrong_group",
        "unsafe_legacy_slug",
        "naive_time",
    ],
)
def test_combined_catalog_validates_pending_sources_before_ingestion(mutation):
    data = catalog()
    source = data["sources"][0]
    meta = data["discovery"]["documents"][source["doc_id"]]
    if mutation == "unknown_source_field":
        source["vehicle_group"] = "cars"
    elif mutation == "wrong_format":
        source["format"] = "markdown"
    elif mutation == "unknown_page":
        meta["source_pages"] = ["https://example.com/page"]
    elif mutation == "wrong_group":
        meta["vehicle_group"] = "buses"
    elif mutation == "unsafe_legacy_slug":
        meta["legacy_slug"] = "../escape"
    else:
        source["retrieved_at"] = "2026-11-06T00:00:00"
    with pytest.raises(ValueError):
        WarrantyManifest.model_validate(data)


def test_legacy_pdf_migrates_with_verified_checksum(collector, monkeypatch):
    assert main(["warranty", "collect"]) == 0
    (document,) = load_manifest(collector.path)
    raw = source_path(collector.root / "raw", document)
    legacy = collector.root / "raw/warranty-books/fx-car.pdf"
    legacy.parent.mkdir()
    raw.replace(legacy)
    data = yaml.safe_load(collector.path.read_text())
    data["discovery"]["documents"][document.doc_id]["legacy_slug"] = "fx-car"
    collector.path.write_text(yaml.safe_dump(data))
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen",
        lambda *a, **kw: pytest.fail("Verified existing PDF needs no download"),
    )
    assert main(["warranty", "collect"]) == 0
    assert raw.is_file() and not legacy.exists()
    assert list(raw.parent.iterdir()) == [raw]


def test_old_extraction_command_forwards_to_pdf_collection(monkeypatch):
    calls = []
    monkeypatch.setattr(
        extract_warranty_policies, "warranty_main", lambda args: calls.append(args) or 0
    )
    assert extract_warranty_policies.main(["--fetch", "--dry-run"]) == 0
    assert calls == [["collect", "--dry-run"]]


def test_repository_catalog_contains_pdf_sources_only_and_keeps_groups_separate():
    root = Path(__file__).resolve().parents[2] / "data/manifest"
    data = load_warranty_manifest(root / "warranty_books.yaml")
    assert data.sources
    assert {meta.vehicle_group for meta in data.discovery.documents.values()} == {
        "cars",
        "motorcycles",
        "buses",
    }
    assert all(source.format == "pdf" for source in data.sources)
    assert not (
        {source.doc_id for source in data.sources}
        & {doc.doc_id for doc in load_manifest(root / "sources.yaml")}
    )
    assert all(doc.doc_type != "warranty_policy" for doc in load_manifest(root / "sources.yaml"))


def test_failed_page_does_not_skip_other_vehicle_groups(collector, monkeypatch):
    def page(uri):
        if uri == PAGE:
            raise OSError("Synthetic request failed")
        filename = "scooter" if uri == MOTORCYCLES else "bus"
        return (
            f'<a href="https://static-cms-prod.vinfastauto.com/{filename}.pdf">'
            f"Sổ bảo hành {filename}</a>"
        )

    monkeypatch.setattr(discovery, "fetch_page", page)
    assert main(["warranty", "discover"]) == 1
    data = load_warranty_manifest(collector.path)
    assert len(data.sources) == 3
    assert data.discovery.documents["fx-car-warranty-book-vi"].listed
    assert report(collector.root)["counts"] == {"error": 1, "discovered": 2}


def test_duplicate_pdf_content_does_not_publish_duplicate_checksums(collector, monkeypatch):
    data = catalog()
    second = book("fx-two-warranty-book-vi", URI.replace("fx-car", "fx-two"))
    data["sources"].append(second)
    data["discovery"]["documents"][second["doc_id"]] = copy.deepcopy(
        data["discovery"]["documents"][data["sources"][0]["doc_id"]]
    )
    collector.path.write_text(yaml.safe_dump(data))
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen",
        lambda request, **kw: Response(request.full_url, b"%PDF-1.4\nsame file"),
    )
    assert main(["warranty", "collect"]) == 1
    assert len(load_manifest(collector.path)) == 1
    assert report(collector.root)["counts"] == {"downloaded": 1, "error": 1}


def test_403_explains_saved_html_fallback(monkeypatch):
    calls = []

    def forbidden(request, **kwargs):
        calls.append(request.full_url)
        raise HTTPError(request.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(discovery, "urlopen", forbidden)
    with pytest.raises(ValueError, match="--html-file"):
        discovery.fetch_page(PAGE)
    assert len(calls) == 1


def test_discover_bootstraps_pdf_list_from_only_landing_pages(collector, monkeypatch):
    data = catalog()
    data["sources"] = []
    data["discovery"]["documents"] = {}
    collector.path.write_text(yaml.safe_dump(data))
    monkeypatch.setattr(
        discovery, "fetch_page", lambda uri: f'<a href="{URI}">Sổ bảo hành Synthetic Car</a>'
    )
    assert main(["warranty", "discover", "--vehicle-group", "cars"]) == 0
    discovered = load_warranty_manifest(collector.path)
    assert len(discovered.sources) == 1
    assert discovered.sources[0].source_uri == URI
    assert discovered.sources[0].checksum_sha256 is None
    assert main(["warranty", "collect"]) == 0
    assert len(load_manifest(collector.path)) == 1
