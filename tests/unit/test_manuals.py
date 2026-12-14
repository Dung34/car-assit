"""Manual collection uses synthetic API responses and PDFs, without network or DB."""

import copy
import io
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml

from scripts import collect_manual_html, collect_manual_pdfs
from scripts.scape.inputs import load_manifest
from scripts.scape.manuals import api, discovery
from scripts.scape.manuals import cli as manuals
from scripts.scape.manuals.storage import document_id, load_survey
from scripts.scrape import main
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.parsers.markdown import MarkdownParser
from src.ingestion.source_paths import source_path

PDF_URL = "https://om.vinfastauto.com/synthetic-manual.pdf"
PDF = b"%PDF-1.4\nSynthetic manual used only for downloader tests\n"


def item(name="Synthetic EV", year=2026, status="html_only"):
    result = {
        "model_name": name,
        "model_code": name,
        "year": str(year),
        "category": "synthetic",
        "status": status,
        "menu_api_url": api.menu_url(name, year),
        "pdf_url": PDF_URL if status == "pdf" else None,
    }
    result["doc_id"] = document_id(result)
    return result


def menu():
    return {
        "success": True,
        "data": [
            {
                "id": 0,
                "name": "Sổ tay",
                "level": 1,
                "childs": [
                    {
                        "id": 1,
                        "name": "An toàn",
                        "level": 2,
                        "content_revision": "r1",
                        "html": '<p>Nội dung an toàn.</p><img src="/image.png">',
                    },
                    {
                        "id": 2,
                        "name": "Vận hành",
                        "level": 2,
                        "content_revision": "r1",
                        "html_deferred": True,
                    },
                    {"id": 3, "name": "Mục rỗng", "level": 2},
                    {
                        "id": 4,
                        "name": "Tài liệu liên kết",
                        "level": 2,
                        "content_revision": "r1",
                        "href": "/linked.pdf",
                    },
                ],
            }
        ],
    }


class Response(io.BytesIO):
    headers = {"Content-Type": "application/pdf"}

    def geturl(self):
        return PDF_URL


@pytest.fixture
def collector(tmp_path, monkeypatch):
    manifests = tmp_path / "manifest"
    manifests.mkdir()
    entries = [item("Synthetic ICE", 2019, "pdf"), item(year=2025), item()]
    (manifests / "manual_survey.yaml").write_text(yaml.safe_dump({"manuals": entries}))
    (manifests / "manuals.yaml").write_text("sources: []\n")
    (manifests / "sources.yaml").write_text("# other groups\nsources: []\n")
    calls = []

    def request(uri, limiter):
        calls.append(uri)
        query = parse_qs(urlsplit(uri).query)
        if urlsplit(uri).path.endswith("carModel"):
            return {
                "success": True,
                "data": {
                    "models": {
                        "synthetic": [
                            {
                                "model_name": "Synthetic ICE",
                                "model_code": "Synthetic ICE",
                                "versions": [2019],
                            },
                            {
                                "model_name": "Synthetic EV",
                                "model_code": "Synthetic EV",
                                "versions": [2025, 2026],
                            },
                        ]
                    }
                },
            }
        if query["carModel"] == ["Synthetic ICE"]:
            return {"success": True, "pdf": PDF_URL}
        if "chapter" in query:
            chapter = query["chapter"][0]
            return {
                "success": True,
                "chapter_id": chapter,
                "data": [
                    {
                        "id": int(chapter),
                        "name": "Vận hành",
                        "level": 2,
                        "html": (
                            "<p>Nội dung vận hành.</p>" "<ul><li>Kiểm tra trước khi lái.</li></ul>"
                        ),
                    }
                ],
            }
        return copy.deepcopy(menu())

    monkeypatch.setattr(api, "request_json", request)
    monkeypatch.setattr(manuals, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr("scripts.scape.common.http.urlopen", lambda *a, **kw: Response(PDF))
    return SimpleNamespace(root=tmp_path, entries=entries, calls=calls, request=request)


def report(root):
    path = sorted((root / "processed/manuals").glob("*/report.json"))[-1]
    return json.loads(path.read_text())


def test_collect_groups_outputs_and_registers_complete_ingestable_documents(collector):
    root = collector.root
    unrelated = (root / "manifest/sources.yaml").read_bytes()
    assert main(["manuals", "collect", "--workers", "1"]) == 0
    documents = load_manifest(root / "manifest/manuals.yaml")
    assert {doc.format for doc in documents} == {"pdf", "markdown"}
    markdown = next(doc for doc in documents if doc.format == "markdown")
    path = source_path(root / "raw", markdown)
    assert path == root / "processed/manuals/markdown" / f"{markdown.doc_id}.md"
    assert list((root / "processed/manuals/markdown").iterdir()) == [path]
    text = path.read_text()
    for content in (
        "Sổ tay / An toàn",
        "Sổ tay / Vận hành",
        "Sổ tay / Mục rỗng",
        "Sổ tay / Tài liệu liên kết",
        "Nội dung vận hành",
        "Nguồn:",
    ):
        assert content in text
    assert text.index("Sổ tay / An toàn") < text.index("Sổ tay / Vận hành")
    parsed = MarkdownParser().parse(path, markdown)
    assert FixedSizeChunker().chunk(parsed)
    assert (root / "processed/manuals/cache" / markdown.doc_id / "menu.json").is_file()
    assert not (root / "derived").exists()
    assert (root / "manifest/sources.yaml").read_bytes() == unrelated
    result = next(d for d in report(root)["documents"] if d["format"] == "markdown")
    assert result["sections_accounted_for"] == result["sections_expected"] == 4
    assert result["empty_sections"][0]["section_id"] == "3"
    assert result["linked_sections"] == ["4"]
    assert result["image_sections"] == ["1"]
    assert not any("version=2025" in uri for uri in collector.calls)


def test_rerun_reuses_chapter_cache_and_keeps_metadata(collector):
    assert main(["manuals", "collect"]) == 0
    path = collector.root / "manifest/manuals.yaml"
    previous = load_manifest(path)
    collector.calls.clear()
    assert main(["manuals", "collect"]) == 0
    assert load_manifest(path) == previous
    assert not any("chapter=" in uri for uri in collector.calls)
    assert report(collector.root)["counts"] == {"present": 1, "complete": 1}


def test_failed_refresh_keeps_published_markdown_and_manifest(collector, monkeypatch):
    assert main(["manuals", "collect", "--kind", "html"]) == 0
    manifest = collector.root / "manifest/manuals.yaml"
    original_manifest = manifest.read_bytes()
    (document,) = load_manifest(manifest)
    raw = source_path(collector.root / "raw", document)
    original_markdown = raw.read_bytes()

    def fail(uri, limiter):
        if "chapter=" in uri:
            raise ValueError("Synthetic chapter request failed")
        return collector.request(uri, limiter)

    monkeypatch.setattr(api, "request_json", fail)
    assert main(["manuals", "collect", "--kind", "html", "--refresh"]) == 1
    assert manifest.read_bytes() == original_manifest
    assert raw.read_bytes() == original_markdown
    result = report(collector.root)["documents"][0]
    assert result["status"] == "incomplete"
    assert result["missing_sections"][0]["section_id"] == "2"


def test_new_incomplete_manual_never_exports_partial_markdown(collector, monkeypatch):
    def fail(uri, limiter):
        if "chapter=" in uri:
            raise ValueError("Synthetic missing chapter")
        return collector.request(uri, limiter)

    monkeypatch.setattr(api, "request_json", fail)
    assert main(["manuals", "collect", "--kind", "html"]) == 1
    assert not (collector.root / "processed/manuals/markdown").exists()
    assert load_manifest(collector.root / "manifest/manuals.yaml") == []


def test_changed_content_keeps_registered_version(collector, monkeypatch):
    assert main(["manuals", "collect", "--kind", "html"]) == 0
    manifest = collector.root / "manifest/manuals.yaml"
    before = manifest.read_bytes()
    (document,) = load_manifest(manifest)
    raw = source_path(collector.root / "raw", document)
    content = raw.read_bytes()

    def changed(uri, limiter):
        payload = collector.request(uri, limiter)
        if "chapter=" not in uri:
            payload["data"][0]["childs"][0]["html"] = "<p>New content.</p>"
        return payload

    monkeypatch.setattr(api, "request_json", changed)
    assert main(["manuals", "collect", "--kind", "html", "--refresh"]) == 1
    assert raw.read_bytes() == content
    assert manifest.read_bytes() == before
    assert "new document version" in report(collector.root)["documents"][0]["error"]


def test_dry_run_filter_and_custom_report_directory(collector):
    root = collector.root
    assert main(["manuals", "collect", "--model", "Synthetic EV", "--dry-run"]) == 0
    assert collector.calls == []
    assert not (root / "raw").exists()
    assert not (root / "processed").exists()
    assert main(["manuals", "collect", "--model", "unknown", "--dry-run"]) == 1
    out = root / "reports"
    assert main(["manuals", "collect", "--model", "Synthetic ICE", "--out", str(out)]) == 0
    assert len(list(out.glob("*/report.json"))) == 1
    assert not (root / "processed/manuals").exists()
    assert (root / "raw/manuals/pdf").is_dir()


def test_discover_preserves_identity_and_collection_for_unchanged_source(collector):
    assert main(["manuals", "collect"]) == 0
    path = collector.root / "manifest/manual_survey.yaml"
    before = load_survey(path)
    assert main(["manuals", "discover"]) == 0
    after = load_survey(path)
    assert [x["doc_id"] for x in after["manuals"]] == [x["doc_id"] for x in before["manuals"]]
    assert after["manuals"][0]["collection"] == before["manuals"][0]["collection"]
    assert report(collector.root)["counts"] == {"pdf": 1, "html_only": 2}


def test_latest_year_error_does_not_fall_back_to_older_html():
    survey = {"manuals": [item(year=2025), item(year=2026, status="error")]}
    assert discovery.select(survey, "html") == []


def test_local_pdf_mismatch_preserves_file_and_registered_document(collector):
    assert main(["manuals", "collect", "--kind", "pdf"]) == 0
    manifest = collector.root / "manifest/manuals.yaml"
    (document,) = load_manifest(manifest)
    raw = source_path(collector.root / "raw", document)
    original_manifest = manifest.read_bytes()
    raw.write_bytes(b"locally modified")
    assert main(["manuals", "collect", "--kind", "pdf"]) == 1
    assert raw.read_bytes() == b"locally modified"
    assert manifest.read_bytes() == original_manifest


def test_pdf_failure_does_not_skip_html_collection(collector, monkeypatch):
    monkeypatch.setattr(
        "scripts.scape.common.http.urlopen", lambda *a, **kw: Response(b"not a PDF")
    )
    assert main(["manuals", "collect"]) == 1
    documents = load_manifest(collector.root / "manifest/manuals.yaml")
    assert len(documents) == 1 and documents[0].format == "markdown"
    assert report(collector.root)["counts"] == {"error": 1, "complete": 1}


def test_legacy_artifacts_migrate_only_after_checksum_verification(collector):
    root = collector.root
    assert main(["manuals", "collect"]) == 0
    documents = load_manifest(root / "manifest/manuals.yaml")
    for document in documents:
        path = source_path(root / "raw", document)
        legacy = (
            root / "raw/manuals" / path.name
            if document.format == "pdf"
            else root / "derived/manuals" / path.name
        )
        legacy.parent.mkdir(parents=True, exist_ok=True)
        path.replace(legacy)
    assert main(["manuals", "collect"]) == 0
    assert all(source_path(root / "raw", document).is_file() for document in documents)
    assert not list((root / "derived/manuals").glob("*.md"))


def test_legacy_commands_forward_to_manuals(monkeypatch):
    calls = []

    def run(args):
        calls.append(args)
        return 0

    monkeypatch.setattr(collect_manual_pdfs, "manuals_main", run)
    monkeypatch.setattr(collect_manual_html, "manuals_main", run)
    assert collect_manual_pdfs.main(["discover"]) == 0
    assert collect_manual_pdfs.main(["download", "--dry-run"]) == 0
    assert collect_manual_html.main(["--model", "Synthetic EV"]) == 0
    assert calls == [
        ["discover"],
        ["collect", "--kind", "pdf", "--dry-run"],
        ["collect", "--kind", "html", "--model", "Synthetic EV"],
    ]


@pytest.mark.parametrize("chapter_ids", [["../escape"], [2, 2]])
def test_invalid_chapter_ids_never_export_markdown(collector, monkeypatch, chapter_ids):
    payload = {
        "success": True,
        "data": [
            {"id": identity, "name": "Invalid", "level": 2, "html": "<p>content</p>"}
            for identity in chapter_ids
        ],
    }
    monkeypatch.setattr(api, "request_json", lambda *a: payload)
    assert main(["manuals", "collect", "--kind", "html"]) == 1
    assert not (collector.root / "processed/manuals/markdown").exists()


def test_group_manifests_and_survey_validate_for_ingestion():
    root = Path(__file__).resolve().parents[2] / "data/manifest"
    documents = load_manifest(root / "manuals.yaml")
    survey = load_survey(root / "manual_survey.yaml")
    assert documents and survey["manuals"]
    assert all(doc.doc_type == "manual" for doc in documents)
    assert not (
        {doc.doc_id for doc in documents}
        & {doc.doc_id for doc in load_manifest(root / "sources.yaml")}
    )


def test_api_retries_failures_and_rejects_oversized_response(monkeypatch):
    calls = []
    monkeypatch.setattr(api.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(api, "MAX_RESPONSE_BYTES", 8)
    uri = api.menu_url("Synthetic EV", 2026)

    class APIResponse(io.BytesIO):
        def geturl(self):
            return uri

    def respond(*args, **kwargs):
        calls.append(args[0].full_url)
        return APIResponse(b"x" * 20)

    monkeypatch.setattr(api, "urlopen", respond)
    with pytest.raises(ValueError, match="after 3 attempts"):
        api.request_json(uri, api.RateLimiter(0))
    assert len(calls) == 3


def test_api_rejects_redirect_before_accepting_content(monkeypatch):
    monkeypatch.setattr(api.time, "sleep", lambda seconds: None)

    class RedirectResponse(io.BytesIO):
        def geturl(self):
            return "https://example.test/redirect"

    monkeypatch.setattr(api, "urlopen", lambda *a, **kw: RedirectResponse(b'{"success":true}'))
    with pytest.raises(ValueError, match="redirect"):
        api.request_json(api.menu_url("Synthetic EV", 2026), api.RateLimiter(0))


def test_discover_error_keeps_published_documents_and_previous_survey(collector, monkeypatch):
    assert main(["manuals", "collect"]) == 0
    documents = (collector.root / "manifest/manuals.yaml").read_bytes()
    survey_path = collector.root / "manifest/manual_survey.yaml"
    original = survey_path.read_bytes()
    monkeypatch.setattr(api, "request_json", lambda *a: {"data": {"models": []}})
    assert main(["manuals", "discover"]) == 1
    assert survey_path.read_bytes() == original
    assert (collector.root / "manifest/manuals.yaml").read_bytes() == documents


def test_pdf_requires_correct_content_type(collector, monkeypatch):
    response = Response(PDF)
    response.headers = {"Content-Type": "text/html"}
    monkeypatch.setattr("scripts.scape.common.http.urlopen", lambda *a, **kw: response)
    assert main(["manuals", "collect", "--kind", "pdf"]) == 1
    assert not list((collector.root / "raw/manuals/pdf").glob("*.pdf"))
