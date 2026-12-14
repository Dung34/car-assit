"""Reviewed PDF text joins ordinary ingestion without legacy OCR folders or VLM."""

import json
from pathlib import Path
from unittest.mock import Mock

import pymupdf
import pytest

from src.core.config import Settings
from src.core.files import checksum_file as sha256
from src.domain.documents import DocumentWriteResult, PageText, ParsedDocument
from src.ingestion.chunkers.structured import StructuredChunker
from src.ingestion.errors import IngestionError
from src.ingestion.ocr.reviewed import ReviewedOCRCatalog, ReviewedPDFParser
from src.ingestion.pipeline import IngestionPipeline
from src.ingestion.wiring import build_ingestion, make_chunker

APP = Path(__file__).resolve().parents[2]


@pytest.fixture
def reviewed(tmp_path, make_document):
    pdf = tmp_path / "source.pdf"
    with pymupdf.open() as doc:
        for _ in range(3):
            doc.new_page().insert_text((72, 72), "WRONG native layer")
        doc.save(pdf)
    document = make_document(
        pdf,
        doc_id="reviewed-manual",
        model="Fadil",
        source_uri="https://om.vinfastauto.com/book.pdf",
    )
    folder = tmp_path / "review"
    folder.mkdir()
    texts = ["Dung tích xy lanh 1399 cm³.", "UNVERIFIED DIAGRAM", "Bugi | ○ | ○ | ●"]
    hashes = {}
    for n, text in enumerate(texts, 1):
        path = folder / f"pdf-{n:03}.txt"
        path.write_text(text)
        hashes[str(n)] = sha256(path)
    log = folder / "review-log.json"
    log.write_text(json.dumps([{"pdf_page": n} for n in range(1, 4)]))
    lock = tmp_path / "lock.json"
    lock.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "documents": [
                    {
                        "document": document.model_dump(mode="json"),
                        "bundle": "processed/does-not-exist",
                        "review_log": "review/review-log.json",
                        "page_count": 3,
                        "page_text_sha256": hashes,
                        "pinned_files": {"review/review-log.json": sha256(log)},
                        "excluded_pages": {"2": "Unreadable diagram"},
                        "page_warnings": {"3": ["Source wording requires verification"]},
                        "printed_pages": {"1": 10, "3": 12},
                    }
                ],
            }
        )
    )
    return pdf, document, ReviewedOCRCatalog(lock, tmp_path), folder


def test_git_transcripts_override_wrong_native_text_and_keep_physical_pages(reviewed):
    pdf, doc, catalog, _ = reviewed
    native = Mock()
    result = ReviewedPDFParser(native, catalog).parse(pdf, doc)
    native.parse.assert_not_called()
    assert [p.page for p in result.pages] == [1, 2, 3]
    assert result.pages[0].text == "Dung tích xy lanh 1399 cm³."
    assert result.pages[0].page_label == "10"
    assert result.pages[1].text == ""
    chunks = StructuredChunker().chunk(result)
    assert {c.page_start for c in chunks} == {1, 3}
    assert "UNVERIFIED" not in " ".join(c.text for c in chunks)
    assert "Source wording requires verification" in chunks[-1].text


@pytest.mark.parametrize("target", ["pdf-001.txt", "review-log.json"])
def test_tampered_review_is_rejected_before_database_write(reviewed, target):
    pdf, doc, catalog, folder = reviewed
    (folder / target).write_text("changed")
    store = Mock()
    pipeline = IngestionPipeline(store, StructuredChunker(), (ReviewedPDFParser(Mock(), catalog),))
    with pytest.raises(IngestionError):
        pipeline.ingest(pdf, doc)
    store.write.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"model": "VF 8"},
        {"model": None},
        {"checksum_sha256": "f" * 64},
        {"doc_type": "warranty_policy"},
    ],
)
def test_source_identity_model_and_type_cannot_be_mixed(reviewed, changes):
    _, doc, catalog, _ = reviewed
    with pytest.raises(IngestionError):
        catalog.entry_for(doc.model_copy(update=changes))


def test_identical_uploaded_pdf_can_use_review_text_without_changing_input_metadata(reviewed):
    pdf, doc, catalog, _ = reviewed
    alias = doc.model_copy(update={"doc_id": "upload-alias"})
    result = catalog.parse(pdf, alias)
    assert result.document == alias


def test_unregistered_pdf_keeps_native_parser(reviewed):
    pdf, doc, catalog, _ = reviewed
    unknown = doc.model_copy(update={"doc_id": "new-manual", "checksum_sha256": "a" * 64})
    native = Mock()
    native.parse.return_value = ParsedDocument(
        document=unknown, pages=[PageText(page=1, text="Native")]
    )
    parser = ReviewedPDFParser(native, catalog)
    assert parser.parse(pdf, unknown) == native.parse.return_value
    native.parse.assert_called_once_with(pdf, unknown)


def test_common_wiring_has_one_hash_and_uses_ocr_figure_processor(reviewed, monkeypatch):
    pdf, doc, catalog, _ = reviewed
    monkeypatch.setattr("src.ingestion.wiring.ReviewedOCRCatalog", lambda *_: catalog)
    settings = Settings(_env_file=None, config_path=APP / "configs/base.yaml", reviewed_ocr=True)
    store = Mock()
    store.write.side_effect = lambda d, chunks, **kwargs: DocumentWriteResult(
        document=d, chunks=chunks, status="stored"
    )
    pipeline = build_ingestion(settings, store)
    pipeline.figures = Mock()
    pipeline.figures.process.return_value = ([], [], [])
    result = pipeline.ingest(pdf, doc)
    pipeline.figures.process.assert_called_once()
    assert make_chunker(settings).config_hash() == pipeline.chunker.config_hash()
    legacy = make_chunker(settings.model_copy(update={"reviewed_ocr": False}))
    assert legacy.config_hash() == pipeline.chunker.config_hash()
    assert all(c.chunk_config_hash == pipeline.chunker.config_hash() for c in result.chunks)
    assert result.warnings.count("reviewed_ocr_source") == 1


def test_review_lock_revision_changes_document_revision(reviewed):
    _, doc, catalog, _ = reviewed
    before = catalog.fingerprint(catalog.entry_for(doc), doc)
    lock = json.loads(catalog.lock_path.read_text())
    lock["documents"][0]["review_status"] = "new reviewed source revision"
    catalog.lock_path.write_text(json.dumps(lock))
    updated = ReviewedOCRCatalog(catalog.lock_path, catalog.root)
    assert updated.fingerprint(updated.entry_for(doc), doc) != before


@pytest.mark.parametrize("fmt", ["pdf", "markdown", "html"])
def test_ocr_toggle_preserves_native_parse_text_boundaries_and_metadata(
    reviewed, tmp_path, pdf_file, markdown_file, make_document, monkeypatch, fmt
):
    _, _, catalog, _ = reviewed
    monkeypatch.setattr("src.ingestion.wiring.ReviewedOCRCatalog", lambda *_: catalog)
    if fmt == "html":
        source = tmp_path / "native.html"
        source.write_text(
            '<article data-id="1" data-chapter="Sách" data-title="HDSD">'
            "<p>Thắt dây đai an toàn đúng cách.</p></article>"
        )
    else:
        source = pdf_file if fmt == "pdf" else markdown_file
    doc = make_document(source, doc_id="native-source", format=fmt)
    settings = Settings(_env_file=None, config_path=APP / "configs/base.yaml", data_dir=tmp_path)
    results = []
    for enabled in [False, True]:
        pipeline = build_ingestion(
            settings.model_copy(update={"reviewed_ocr": enabled}),
            Mock(),
        )
        parser = next(p for p in pipeline.parsers if fmt in p.formats)
        parsed = parser.parse(source, doc)
        chunks = [
            c.model_dump(exclude={"chunk_id", "chunk_config_hash"})
            for c in pipeline.chunker.chunk(parsed)
        ]
        results.append((parsed, chunks))
    assert results[0] == results[1]


def test_editorial_header_and_unicode_are_cleaned_before_blocks_and_chunks(reviewed):
    import unicodedata

    from src.ingestion.ocr.text import clean_transcript

    pdf, doc, catalog, folder = reviewed
    raw = "[Đầu trang nguồn: Chăm sóc xe]\nBa\u0309o ha\u0300nh\x00 pin."
    transcript = folder / "pdf-001.txt"
    transcript.write_text(raw, encoding="utf-8")
    entry = catalog.entry_for(doc)
    entry["page_text_sha256"]["1"] = sha256(transcript)
    parsed = catalog.parse(pdf, doc)
    assert parsed.pages[0].text == clean_transcript(raw) == "Bảo hành pin."
    assert unicodedata.is_normalized("NFC", parsed.pages[0].text)
    assert "Đầu trang nguồn" not in " ".join(c.text for c in StructuredChunker().chunk(parsed))


def test_text_helper_revision_is_covered_by_document_fingerprint(reviewed, monkeypatch):
    import src.ingestion.ocr.reviewed as module

    _, doc, catalog, _ = reviewed
    entry = catalog.entry_for(doc)
    before = catalog.fingerprint(entry, doc)
    original = module.sha256
    monkeypatch.setattr(
        module, "sha256", lambda path: "changed" if path.name == "text.py" else original(path)
    )
    assert catalog.fingerprint(entry, doc) != before


def test_other_document_metadata_does_not_change_this_document_revision(reviewed):
    from copy import deepcopy

    _, doc, catalog, _ = reviewed
    entry = catalog.entry_for(doc)
    before = catalog.fingerprint(entry, doc)
    other = deepcopy(entry)
    other["document"]["doc_id"] = "another-manual"
    other["document"]["checksum_sha256"] = "a" * 64
    catalog.entries["a" * 64] = other
    assert catalog.fingerprint(entry, doc) == before


def test_ocr_cli_has_explicit_on_off_and_no_global_hash_dependency():
    from scripts.ingest import build_parser

    parser = build_parser()
    assert parser.parse_args(["--export-only"]).reviewed_ocr is None
    assert parser.parse_args(["--export-only", "--reviewed-ocr"]).reviewed_ocr is True
    assert parser.parse_args(["--export-only", "--no-reviewed-ocr"]).reviewed_ocr is False


def test_reviewed_ocr_lives_with_reviewed_data_under_data_dir():
    from src.ingestion.ocr.figure_assets import CROP_PLAN
    from src.ingestion.ocr.reviewed import REVIEW_LOCK

    repo_data = APP / "data"
    for relative in (REVIEW_LOCK, CROP_PLAN):
        assert relative.parts[:2] == ("reviewed", "ocr") and (repo_data / relative).is_file()


def test_atomic_write_concurrent_writers_do_not_share_a_temp_file(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from src.core.files import atomic_write

    target = tmp_path / "shared.json"

    def write(n):
        atomic_write(target, json.dumps({"n": n, "text": "Tiếng Việt"}, ensure_ascii=False))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(40)))
    assert json.loads(target.read_text(encoding="utf-8"))["n"] in range(40)
    assert list(tmp_path.iterdir()) == [target]


def test_pipeline_validates_source_once_and_direct_parser_still_validates(reviewed, monkeypatch):
    import src.ingestion.ocr.reviewed as module

    pdf, doc, catalog, _ = reviewed
    calls = Mock(wraps=module.validate_source)
    monkeypatch.setattr(module, "validate_source", calls)
    store = Mock()
    store.write.side_effect = lambda d, chunks, **kwargs: DocumentWriteResult(
        document=d, chunks=chunks, status="stored"
    )
    pipeline = IngestionPipeline(store, StructuredChunker(), (ReviewedPDFParser(Mock(), catalog),))
    pipeline.ingest(pdf, doc)
    calls.assert_not_called()  # Pipeline already validated at its own boundary.
    catalog.parse(pdf, doc)
    calls.assert_called_once_with(pdf, doc)


def test_metadata_used_in_chunk_headers_changes_document_revision(reviewed):
    pdf, doc, catalog, _ = reviewed
    before = catalog.parse(pdf, doc)
    renamed = doc.model_copy(update={"title": "Tiêu đề mới đã cập nhật"})
    after = catalog.parse(pdf, renamed)
    assert before.processing_revision != after.processing_revision
    assert "Tiêu đề mới đã cập nhật" in StructuredChunker().chunk(after)[0].text
