"""Regression cases discovered while preparing the collector branch merge."""

import io

import pytest
import yaml

from scripts import download_sources
from scripts.scape.common.paths import source_path
from scripts.scape.manuals import api, cli
from scripts.scape.manuals.storage import load_documents
from src.core.config import get_settings


@pytest.mark.parametrize("mode", ["environment", "absolute", "relative", "manifest"])
def test_downloader_uses_configured_data_dir_and_matching_default_catalog(
    mode,
    tmp_path,
    pdf_file,
    make_document,
    monkeypatch,
):
    configured = tmp_path / "configured"
    selected = configured if mode in {"environment", "manifest"} else tmp_path / "selected"
    monkeypatch.setenv("DATA_DIR", str(configured))
    monkeypatch.setattr(download_sources, "APP_DIR", tmp_path)
    get_settings.cache_clear()
    args = []
    if mode in {"absolute", "relative"}:
        args += ["--data-dir", str(selected) if mode == "absolute" else "selected"]
    catalog = selected / "manifest/sources.yaml"
    if mode == "manifest":
        catalog = tmp_path / "custom.yaml"
        args += ["--manifest", "custom.yaml"]
    catalog.parent.mkdir(parents=True, exist_ok=True)
    document = make_document(
        pdf_file, source_uri="https://static-cms-prod.vinfastauto.com/test.pdf"
    )
    source = document.model_dump(mode="json") | {"checksum_sha256": None, "retrieved_at": None}
    catalog.write_text(yaml.safe_dump({"sources": [source]}))

    class Response(io.BytesIO):
        def geturl(self):
            return document.source_uri

    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen", lambda *a, **kw: Response(pdf_file.read_bytes())
    )
    try:
        assert download_sources.main(args) == 0
        assert source_path(selected / "raw", document).read_bytes() == pdf_file.read_bytes()
        assert (
            yaml.safe_load(catalog.read_text())["sources"][0]["checksum_sha256"]
            == document.checksum_sha256
        )
        if selected != configured:
            assert not configured.exists()
    finally:
        get_settings.cache_clear()


def test_manual_collector_rejects_pending_without_losing_catalog_entries(
    tmp_path,
    markdown_file,
    make_document,
    monkeypatch,
    capsys,
):
    path = tmp_path / "manifest/manuals.yaml"
    path.parent.mkdir()
    ready = make_document(markdown_file).model_dump(mode="json")
    pending = ready | {"doc_id": "pending-manual", "checksum_sha256": None, "retrieved_at": None}
    path.write_text(yaml.safe_dump({"sources": [ready, pending]}))
    original = path.read_bytes()
    monkeypatch.setattr(api, "request_json", lambda *a: pytest.fail("Reject before collection"))
    assert cli.main(["collect", "--data-dir", str(tmp_path)]) == 1
    assert "pending entries belong in manual_survey.yaml" in capsys.readouterr().err
    assert path.read_bytes() == original
    assert len(yaml.safe_load(path.read_text())["sources"]) == 2
    assert not (tmp_path / "raw").exists()
    assert not (tmp_path / "processed").exists()


@pytest.mark.parametrize("mutation", ["doc_id", "checksum", "group"])
def test_manual_catalog_still_rejects_duplicates_and_wrong_document_groups(
    mutation,
    tmp_path,
    markdown_file,
    make_document,
):
    ready = make_document(markdown_file).model_dump(mode="json")
    other = ready | {"doc_id": "second-manual", "checksum_sha256": "a" * 64}
    if mutation == "doc_id":
        other["doc_id"] = ready["doc_id"]
    elif mutation == "checksum":
        other["checksum_sha256"] = ready["checksum_sha256"]
    else:
        other["doc_type"] = "sales_policy"
    path = tmp_path / "manuals.yaml"
    path.write_text(yaml.safe_dump({"sources": [ready, other]}))
    original = path.read_bytes()
    with pytest.raises(ValueError):
        load_documents(path)
    assert path.read_bytes() == original
