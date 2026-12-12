"""Synthetic downloads only; no calls to VinFast or the database."""

import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from scripts.scape import brochures
from scripts.scape.common.http import download_source, is_vinfast_url
from scripts.scape.common.paths import source_path
from scripts.scape.inputs import load_manifest
from scripts.scrape import main

URL = "https://static-cms-prod.vinfastauto.com/synthetic-brochure.pdf"
PDF = b"%PDF-1.4\nsynthetic brochure for downloader tests only\n"


class Response(io.BytesIO):
    def __init__(self, content=PDF, url=URL):
        super().__init__(content)
        self.url = url

    def geturl(self):
        return self.url


def source(doc_id="fx-brochure-vi", **overrides):
    return {
        "doc_id": doc_id,
        "title": "Synthetic brochure",
        "source_uri": URL,
        "format": "pdf",
        "doc_type": "spec_sheet",
        "checksum_sha256": None,
        "retrieved_at": None,
        **overrides,
    }


@pytest.fixture
def setup_collector(tmp_path, monkeypatch):
    manifest = tmp_path / "manifest/brochures.yaml"
    manifest.parent.mkdir()
    manifest.write_text(yaml.safe_dump({"sources": [source()]}), encoding="utf-8")
    other_manifest = manifest.with_name("sources.yaml")
    other_manifest.write_text("# unrelated groups\nsources: []\n", encoding="utf-8")
    monkeypatch.setattr(brochures, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr("scripts.scape.common.http.urlopen", lambda *args, **kwargs: Response())
    return tmp_path, manifest


def report(data_dir):
    paths = sorted((data_dir / "processed/brochures").glob("*/report.json"))
    return json.loads(paths[-1].read_text())


def test_first_download_is_grouped_ingestable_and_keeps_other_groups(setup_collector, tmp_path):
    data_dir, manifest = setup_collector
    unrelated = manifest.with_name("sources.yaml").read_bytes()
    output = tmp_path / "custom-report"
    assert main(["brochures", "--out", str(output)]) == 0

    (document,) = load_manifest(manifest)
    raw_path = source_path(data_dir / "raw", document)
    assert raw_path == data_dir / "raw/brochures/fx-brochure-vi.pdf"
    assert raw_path.read_bytes() == PDF
    assert document.checksum_sha256 == hashlib.sha256(PDF).hexdigest()
    metadata = json.loads(raw_path.with_suffix(".meta.json").read_text())
    assert metadata["source_uri"] == metadata["final_uri"] == URL
    assert metadata["retrieved_at"] == document.retrieved_at.isoformat()
    assert metadata["bytes"] == len(PDF)
    (run,) = output.glob("*/report.json")
    assert json.loads(run.read_text())["counts"] == {"downloaded": 1}
    assert not (data_dir / "processed/brochures").exists()
    assert manifest.with_name("sources.yaml").read_bytes() == unrelated


def test_rerun_keeps_acquisition_time_and_never_downloads_again(setup_collector, monkeypatch):
    data_dir, manifest = setup_collector
    assert main(["brochures"]) == 0
    (document,) = load_manifest(manifest)
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen",
        lambda *a, **kw: pytest.fail("Cached PDF must not be downloaded"),
    )
    assert main(["brochures"]) == 0
    assert load_manifest(manifest) == [document]
    assert report(data_dir)["counts"] == {"present": 1}
    assert len(list((data_dir / "processed/brochures").iterdir())) == 2


def test_dry_run_has_no_writes_or_requests(setup_collector, monkeypatch):
    data_dir, manifest = setup_collector
    original = manifest.read_bytes()
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen", lambda *a, **kw: pytest.fail("No network")
    )
    assert main(["brochures", "--dry-run"]) == 0
    assert not (data_dir / "raw").exists()
    assert not (data_dir / "processed").exists()
    assert manifest.read_bytes() == original


def test_failed_pdf_continues_and_only_success_updates_manifest(setup_collector, monkeypatch):
    data_dir, manifest = setup_collector
    manifest.write_text(yaml.safe_dump({"sources": [source("fx-bad"), source("fx-good")]}))
    responses = iter([Response(b"<html>error</html>"), Response()])
    monkeypatch.setattr("scripts.scape.common.http.urlopen", lambda *a, **kw: next(responses))
    assert main(["brochures"]) == 1
    assert report(data_dir)["counts"] == {"error": 1, "downloaded": 1}
    entries = yaml.safe_load(manifest.read_text())["sources"]
    assert entries[0]["checksum_sha256"] is None
    assert entries[1]["checksum_sha256"] == hashlib.sha256(PDF).hexdigest()
    assert sorted(p.name for p in (data_dir / "raw/brochures").iterdir()) == [
        "fx-good.meta.json",
        "fx-good.pdf",
    ]


def test_filter_selects_only_requested_brochure(setup_collector):
    data_dir, manifest = setup_collector
    manifest.write_text(yaml.safe_dump({"sources": [source("fx-one"), source("fx-two")]}))
    assert main(["brochures", "--doc-id", "fx-two"]) == 0
    assert [item["doc_id"] for item in report(data_dir)["documents"]] == ["fx-two"]
    assert not (data_dir / "raw/brochures/fx-one.pdf").exists()


@pytest.mark.parametrize(
    "overrides",
    [
        {"doc_type": "manual"},
        {"format": "markdown"},
        {"doc_id": "../escape"},
        {"source_uri": "https://example.com/a.pdf"},
        {"retrieved_at": "2026-11-06T12:00:00"},
        {"title": ""},
        {"unexpected_field": True},
    ],
)
def test_rejects_wrong_group_or_invalid_metadata_before_writing(setup_collector, overrides):
    data_dir, manifest = setup_collector
    manifest.write_text(yaml.safe_dump({"sources": [source(**overrides)]}))
    assert main(["brochures"]) == 1
    assert not (data_dir / "raw").exists()
    assert not (data_dir / "processed").exists()


def test_rejects_duplicate_ids_and_unknown_filter(setup_collector):
    data_dir, manifest = setup_collector
    assert main(["brochures", "--doc-id", "missing"]) == 1
    manifest.write_text(yaml.safe_dump({"sources": [source(), source()]}))
    assert main(["brochures"]) == 1
    assert not (data_dir / "raw").exists()


def test_local_checksum_mismatch_keeps_pdf_and_manifest(setup_collector):
    data_dir, manifest = setup_collector
    assert main(["brochures"]) == 0
    original = manifest.read_bytes()
    raw = data_dir / "raw/brochures/fx-brochure-vi.pdf"
    raw.write_bytes(b"locally modified")
    assert main(["brochures"]) == 1
    assert raw.read_bytes() == b"locally modified"
    assert manifest.read_bytes() == original
    assert report(data_dir)["counts"] == {"error": 1}


def test_sidecar_recovers_interrupted_manifest_update(setup_collector):
    data_dir, manifest = setup_collector
    original = manifest.read_bytes()
    assert main(["brochures"]) == 0
    (document,) = load_manifest(manifest)
    manifest.write_bytes(original)
    assert main(["brochures"]) == 0
    assert load_manifest(manifest) == [document]
    assert report(data_dir)["counts"] == {"present": 1}


@pytest.mark.parametrize("case", ["changed", "redirect", "oversize", "not_pdf"])
def test_download_validation_preserves_existing_file(tmp_path, monkeypatch, case):
    path = tmp_path / "existing.pdf"
    path.write_bytes(PDF)
    payload = PDF + b"changed" if case == "changed" else PDF
    if case == "not_pdf":
        payload = b"<html>blocked</html>"
    url = "https://example.com/redirect.pdf" if case == "redirect" else URL
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen", lambda *a, **kw: Response(payload, url)
    )
    with pytest.raises(ValueError):
        download_source(
            URL,
            path,
            expected_checksum=hashlib.sha256(PDF).hexdigest(),
            file_format="pdf",
            allowed_url=is_vinfast_url,
            max_bytes=5 if case == "oversize" else 1000,
        )
    assert path.read_bytes() == PDF
    assert list(tmp_path.iterdir()) == [path]


def test_group_manifests_validate_for_ingestion_without_overlapping_ids():
    root = Path(__file__).resolve().parents[2] / "data/manifest"
    documents = load_manifest(root / "brochures.yaml")
    others = load_manifest(root / "sources.yaml")
    assert documents
    assert all(doc.doc_type == "spec_sheet" and doc.format == "pdf" for doc in documents)
    assert not ({doc.doc_id for doc in documents} & {doc.doc_id for doc in others})
    assert all(doc.doc_type != "spec_sheet" for doc in others)


def test_duplicate_download_does_not_publish_an_uningestable_manifest(setup_collector):
    data_dir, manifest = setup_collector
    manifest.write_text(yaml.safe_dump({"sources": [source("fx-one"), source("fx-two")]}))
    assert main(["brochures"]) == 1
    entries = yaml.safe_load(manifest.read_text())["sources"]
    assert entries[0]["checksum_sha256"] == hashlib.sha256(PDF).hexdigest()
    assert entries[1]["checksum_sha256"] is None
    assert report(data_dir)["counts"] == {"downloaded": 1, "error": 1}
