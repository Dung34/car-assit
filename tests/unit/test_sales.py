"""Sales discovery context, PDF collection and reviewed metadata without live requests."""

import copy
import hashlib
import io
from types import SimpleNamespace

import pytest
import yaml

from scripts import collect_sales_policies, extract_sales_policy_validity
from scripts.scape.common.paths import source_path
from scripts.scape.inputs import load_manifest
from scripts.scape.sales import cli as sales
from scripts.scape.sales import discovery
from scripts.scape.sales.schema import ROOT_URL, SalesManifest, load_sales_manifest
from scripts.scrape import main

URI = "https://static-cms-prod.vinfastauto.com/synthetic-policy.pdf"
CAR_PAGE = ROOT_URL + "/cho-xe-oto/2026"
MOTO_PAGE = ROOT_URL + "/cho-xe-may-dien"


def catalog():
    return {
        "sources": [
            {
                "doc_id": "sales-car-2026",
                "title": "Chính sách ô tô",
                "source_uri": URI,
                "format": "pdf",
                "doc_type": "sales_policy",
                "checksum_sha256": None,
                "retrieved_at": None,
            }
        ],
        "discovery": {
            "root_url": ROOT_URL,
            "archive_years": [2026],
            "vehicle_groups": ["cars", "motorcycles"],
            "documents": {
                "sales-car-2026": {
                    "occurrences": [
                        {
                            "vehicle_group": "cars",
                            "archive_year": 2026,
                            "source_page": CAR_PAGE,
                            "source_title": "Chính sách ô tô",
                            "listed": True,
                        }
                    ]
                }
            },
        },
        "validity": {},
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
    path = tmp_path / "manifest/sales_policies.yaml"
    path.parent.mkdir()
    path.write_text(yaml.safe_dump(catalog(), allow_unicode=True))
    monkeypatch.setattr(sales, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    calls = []

    def respond(request, **kwargs):
        calls.append(request.full_url)
        return Response(request.full_url)

    monkeypatch.setattr("scripts.scape.common.http.urlopen", respond)
    return SimpleNamespace(root=tmp_path, path=path, calls=calls)


def test_discovery_uses_group_year_headings_and_excludes_other_categories():
    parser = discovery.PolicyPage(ROOT_URL)
    parser.feed(f"""<h2>Chính sách bán hàng</h2><h3>Cho xe ô tô</h3>
        <h3>Năm 2025</h3><h2>Cũ</h2><a href="/old.pdf">Xem trước</a>
        <h3>Năm 2026</h3><h2>Chính sách áp dụng từ 2025</h2>
        <a href="{URI}#view">Xem <span>trước</span></a>
        <a href="{URI}">Tải về</a>
        <a href="https://example.com/untrusted.pdf">Xem trước</a>
        <h3>Cho xe máy điện</h3><h3>Năm 2026</h3><h2>Chính sách pin</h2>
        <a href="/moto.pdf">Xem trước</a>
        <h2>Hợp đồng mẫu</h2><h3>Cho xe ô tô</h3><h3>Năm 2026</h3>
        <h2>Hợp đồng</h2><a href="/contract.pdf">Xem trước</a>
        <h2>Thông tin trái phiếu</h2><a href="/bond.pdf">Xem trước</a>""")
    rows = parser.records
    assert [row["archive_year"] for row in rows] == [2025, 2026, 2026, 2026]
    assert rows[-1]["vehicle_group"] == "motorcycles"
    assert rows[1]["title"].endswith("2025")
    assert rows[1]["url"] == rows[2]["url"] == URI


def test_scan_visits_shared_motorcycle_year_url_once_and_filters_2025(monkeypatch):
    payload = catalog()
    payload["sources"], payload["discovery"]["documents"] = [], {}
    pages = {
        ROOT_URL: f'<a href="{MOTO_PAGE}">2026</a><a href="{MOTO_PAGE}">2025</a>'
        f'<a href="{ROOT_URL}/cho-xe-oto/2025">2025</a><a href="{CAR_PAGE}">2026</a>',
        CAR_PAGE: f'<h2>Chính sách A</h2><a href="{URI}">Xem trước</a>',
        MOTO_PAGE: '<h3>Năm 2026</h3><h2>Xe máy</h2><a href="/moto.pdf">Xem trước</a>'
        '<h3>Năm 2025</h3><h2>Cũ</h2><a href="/old.pdf">Xem trước</a>',
    }
    calls = []

    def get_page(uri):
        calls.append(uri)
        return pages[uri]

    monkeypatch.setattr(discovery, "_get_page", get_page)
    rows, results = discovery.scan(payload, [2026], ["cars", "motorcycles"])
    assert len(rows) == 2
    assert len(calls) == len(set(calls)) == 3
    updated = discovery.update_catalog(payload, rows, results, [2026], ["cars", "motorcycles"])
    assert updated["discovery"]["last_run"]["complete"]
    assert {row["archive_year"] for row in rows} == {2026}


def test_saved_html_discovery_deduplicates_without_extra_output(collector, monkeypatch):
    html = collector.root / "saved.html"
    html.write_text(
        f'<h2>Chính sách ô tô</h2><a href="{URI}">Xem trước</a>'
        f'<a href="{URI}#download">Tải về</a>'
    )
    monkeypatch.setattr(discovery, "_get_page", lambda uri: pytest.fail("No live requests"))
    assert main(["sales", "discover", "--vehicle-group", "cars", "--html-file", str(html)]) == 0
    payload = load_sales_manifest(collector.path)
    assert len(payload.sources) == 1
    assert payload.sources[0].doc_id == "sales-car-2026"
    assert payload.discovery.last_run["unique_pdf_urls"] == 1
    assert not (collector.root / "raw").exists()
    assert not (collector.root / "processed").exists()


def test_missing_or_failed_scope_does_not_unlist_existing_sources(collector, monkeypatch):
    monkeypatch.setattr(discovery, "_get_page", lambda uri: "<html>blocked</html>")
    assert main(["sales", "discover"]) == 1
    data = load_sales_manifest(collector.path)
    assert data.discovery.documents["sales-car-2026"].occurrences[0].listed
    assert data.discovery.last_run["missing_scopes"] == ["cars/2026", "motorcycles/2026"]

    def failed(uri):
        raise OSError("Synthetic failure")

    monkeypatch.setattr(discovery, "_get_page", failed)
    assert main(["sales", "discover"]) == 1
    assert (
        load_sales_manifest(collector.path)
        .discovery.documents["sales-car-2026"]
        .occurrences[0]
        .listed
    )


def test_catalog_upsert_preserves_semantics_validity_and_shared_pdf_identity(collector):
    assert main(["sales", "collect"]) == 0
    payload = yaml.safe_load(collector.path.read_text())
    payload["validity"] = {
        "sales-car-2026": {
            "checksum_sha256": payload["sources"][0]["checksum_sha256"],
            "validity_review_status": "reviewed",
            "validity_reviewed_at": "2026-11-07T00:00:00Z",
            "effective_periods": [{"valid_from": "2026-01-01"}],
        }
    }
    records = [
        {
            "url": URI,
            "title": "Nhãn mới",
            "vehicle_group": group,
            "archive_year": 2026,
            "source_page": ROOT_URL,
        }
        for group in ["cars", "motorcycles"]
    ]
    updated = discovery.update_catalog(payload, records, [], [2026], ["cars", "motorcycles"])
    assert updated["sources"] == payload["sources"]
    assert updated["validity"] == payload["validity"]
    assert len(updated["discovery"]["documents"]) == 1
    assert not updated["discovery"]["documents"]["sales-car-2026"]["occurrences"][0]["listed"]


def test_collect_pdf_only_and_ingestion_uses_flat_path(collector, pdf_file, monkeypatch):
    content = pdf_file.read_bytes()
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen",
        lambda request, **kw: Response(request.full_url, content),
    )
    assert load_manifest(collector.path) == []
    assert main(["sales", "collect"]) == 0
    (document,) = load_manifest(collector.path)
    path = source_path(collector.root / "raw", document)
    assert path == collector.root / "raw/sale-policies/sales-car-2026.pdf"
    assert path.read_bytes() == content
    assert list(path.parent.iterdir()) == [path]
    assert not (collector.root / "processed").exists()


def test_rerun_and_refresh_preserve_registered_bytes_and_acquisition(collector, monkeypatch):
    assert main(["sales", "collect"]) == 0
    previous = load_manifest(collector.path)
    assert main(["sales", "collect"]) == 0
    assert len(collector.calls) == 1
    assert load_manifest(collector.path) == previous
    path = source_path(collector.root / "raw", previous[0])
    content = path.read_bytes()
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen",
        lambda request, **kw: Response(request.full_url, b"%PDF-1.4\nchanged"),
    )
    assert main(["sales", "collect", "--refresh"]) == 1
    assert path.read_bytes() == content
    assert load_manifest(collector.path) == previous
    path.write_bytes(b"tampered")
    assert main(["sales", "collect"]) == 1
    assert path.read_bytes() == b"tampered"


def test_dry_run_no_writes_and_rejects_out_of_scope_ids(collector):
    previous = collector.path.read_bytes()
    assert main(["sales", "collect", "--dry-run"]) == 0
    assert main(["sales", "collect", "--doc-id", "unknown", "--dry-run"]) == 1
    assert main(["sales", "collect", "--vehicle-group", "motorcycles", "--dry-run"]) == 1
    assert collector.path.read_bytes() == previous
    assert collector.calls == []
    assert not (collector.root / "raw").exists()


def test_catalog_defaults_work_when_optional_fields_are_omitted(collector):
    payload = catalog()
    for key in ("archive_years", "vehicle_groups", "root_url"):
        payload["discovery"].pop(key)
    payload.pop("validity")
    collector.path.write_text(yaml.safe_dump(payload))
    assert main(["sales", "collect", "--dry-run"]) == 0
    assert load_manifest(collector.path) == []


def test_legacy_year_directory_migrates_only_verified_file(collector):
    assert main(["sales", "collect"]) == 0
    (document,) = load_manifest(collector.path)
    path = source_path(collector.root / "raw", document)
    legacy = collector.root / "raw/sales-policies/2026" / path.name
    legacy.parent.mkdir(parents=True)
    path.replace(legacy)
    payload = yaml.safe_load(collector.path.read_text())
    payload["discovery"]["documents"][document.doc_id]["legacy_archive_years"] = [2026]
    collector.path.write_text(yaml.safe_dump(payload))
    assert main(["sales", "collect"]) == 0
    assert path.is_file() and not legacy.exists()
    assert len(collector.calls) == 1


def test_partial_failure_keeps_collecting(collector, monkeypatch):
    payload = catalog()
    second = copy.deepcopy(payload["sources"][0])
    second.update(doc_id="sales-car-other", source_uri=URI.replace("synthetic", "other"))
    payload["sources"].append(second)
    payload["discovery"]["documents"][second["doc_id"]] = copy.deepcopy(
        payload["discovery"]["documents"]["sales-car-2026"]
    )
    collector.path.write_text(yaml.safe_dump(payload))
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen",
        lambda request, **kw: Response(
            request.full_url, b"<html>blocked</html>" if request.full_url == URI else None
        ),
    )
    assert main(["sales", "collect"]) == 1
    assert [source.doc_id for source in load_manifest(collector.path)] == [second["doc_id"]]


@pytest.mark.parametrize(
    "mutation", ["format", "foreign", "wrong_scope", "naive_time", "validity_hash"]
)
def test_schema_validates_pending_sources_and_review_checksum(mutation):
    payload = catalog()
    if mutation == "format":
        payload["sources"][0]["format"] = "markdown"
    elif mutation == "foreign":
        payload["sources"][0]["source_uri"] = "https://example.com/other.pdf"
    elif mutation == "wrong_scope":
        payload["discovery"]["documents"]["sales-car-2026"]["occurrences"][0]["archive_year"] = 2025
    elif mutation == "naive_time":
        payload["sources"][0]["retrieved_at"] = "2026-11-07T00:00:00"
    else:
        payload["validity"]["sales-car-2026"] = {
            "checksum_sha256": "a" * 64,
            "validity_review_status": "reviewed",
            "validity_reviewed_at": "2026-11-07T00:00:00Z",
            "effective_periods": [],
        }
    with pytest.raises(ValueError):
        SalesManifest.model_validate(payload)


def test_apply_review_verifies_pdf_and_updates_only_validity(collector, monkeypatch):
    assert main(["sales", "collect"]) == 0
    payload = yaml.safe_load(collector.path.read_text())
    source = payload["sources"][0]
    review = collector.path.with_name("sales_policy_validity_review.yaml")
    review.write_text(
        yaml.safe_dump(
            {
                "documents": [
                    {
                        "doc_id": source["doc_id"],
                        "archive_year": 2026,
                        "checksum_sha256": source["checksum_sha256"],
                        "review_status": "reviewed",
                        "effective_periods": [
                            {
                                "period_id": "period-1",
                                "review_status": "reviewed",
                                "valid_from": "2026-01-01",
                                "evidence": "Từ 01/01/2026",
                            }
                        ],
                    }
                ]
            }
        )
    )
    script = extract_sales_policy_validity
    monkeypatch.setattr(script, "DATA_DIR", collector.root)
    monkeypatch.setattr(script, "MANIFEST", collector.path)
    monkeypatch.setattr(script, "REVIEW_FILE", review)
    previous = collector.path.read_bytes()
    assert script.apply_review(2026, None, True) == 0
    assert collector.path.read_bytes() == previous
    assert script.apply_review(2026, None, False) == 0
    updated = yaml.safe_load(collector.path.read_text())
    assert updated["sources"] == payload["sources"]
    assert updated["discovery"] == payload["discovery"]
    assert (
        updated["validity"][source["doc_id"]]["effective_periods"][0]["valid_from"] == "2026-01-01"
    )
    path = collector.root / "raw/sale-policies" / f"{source['doc_id']}.pdf"
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="missing or changed"):
        script.apply_review(2026, None, False)
    assert script._merge_previous_review(
        {"checksum_sha256": "a" * 64}, {"checksum_sha256": hashlib.sha256(b"changed").hexdigest()}
    ) == {"checksum_sha256": "a" * 64}


def test_legacy_cli_forwards_to_sales_collector(monkeypatch):
    calls = []
    monkeypatch.setattr(collect_sales_policies, "sales_main", lambda args: calls.append(args) or 0)
    assert collect_sales_policies.main(["download", "--dry-run"]) == 0
    assert calls == [["collect", "--dry-run"]]
