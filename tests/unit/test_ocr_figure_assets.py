"""OCR uses selected crop coordinates; native PDF/HTML keep the existing processor."""

import hashlib
import json
from unittest.mock import Mock

import pymupdf
import pytest

from src.core.files import checksum_file as sha256
from src.ingestion.errors import IngestionError
from src.ingestion.ocr.figure_assets import OCRFigureProcessor


@pytest.fixture
def assets(tmp_path, make_document):
    source = tmp_path / "source.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page(width=200, height=200).draw_rect(
            pymupdf.Rect(20, 20, 80, 80), fill=(0.5, 0.5, 0.5)
        )
        pdf.save(source)
    with pymupdf.open(source) as pdf:
        reference = hashlib.sha256(
            pdf[0]
            .get_pixmap(dpi=200, clip=pymupdf.Rect(18, 18, 82, 82), alpha=False)
            .tobytes("png")
        ).hexdigest()
    document = make_document(source, format="pdf")
    plan = tmp_path / "crops.json"
    data = {
        "schema_version": 1,
        "render_dpi": 200,
        "documents": [
            {
                "source_sha256": document.checksum_sha256,
                "page_count": 1,
                "crops": [
                    {
                        "name": "fig-001-01",
                        "pdf_page": 1,
                        "bbox": [18, 18, 82, 82],
                        "reference_image_sha256": reference,
                    }
                ],
            }
        ],
    }
    plan.write_text(json.dumps(data))
    native = Mock(output_dir=tmp_path / "processed")
    catalog = Mock()
    catalog.entry_for.return_value = {}
    return source, document, plan, native, catalog


def test_ocr_assets_use_common_paths_and_never_generate_captions_or_call_native(assets):
    source, doc, plan, native, catalog = assets
    processor = OCRFigureProcessor(native, catalog, plan, sha256(plan))
    figures, chunks, icons = processor.process(source, doc)
    native.process.assert_not_called()
    assert chunks == icons == []
    figure = figures[0]
    assert figure.image_path == f"figures/{doc.doc_id}/fig-001-01.png"
    assert figure.image_sha256 == sha256(native.output_dir / figure.image_path)
    assert figure.chunk_id is None and figure.callouts == [] and figure.vlm_model == "none"
    assert figure.status == "draft"


def test_unregistered_source_delegates_native_without_changing_options(assets):
    source, doc, plan, native, catalog = assets
    catalog.entry_for.return_value = None
    kwargs = {"config_hash": "deadbeef", "start_seq": 7}
    processor = OCRFigureProcessor(native, catalog, plan, sha256(plan))
    assert processor.process(source, doc, **kwargs) is native.process.return_value
    native.process.assert_called_once_with(source, doc, **kwargs)


def test_tampered_crop_plan_is_rejected_before_writing(assets):
    source, doc, plan, native, catalog = assets
    processor = OCRFigureProcessor(native, catalog, plan, sha256(plan))
    plan.write_text(plan.read_text() + " ")
    with pytest.raises(IngestionError, match="plan checksum"):
        processor.process(source, doc)
    assert not native.output_dir.exists()


def test_uploaded_doc_id_has_its_own_asset_directory(assets):
    source, doc, plan, native, catalog = assets
    uploaded = doc.model_copy(update={"doc_id": "uploaded-manual"})
    figures, _, _ = OCRFigureProcessor(native, catalog, plan, sha256(plan)).process(
        source, uploaded
    )
    assert figures[0].doc_id == "uploaded-manual"
    assert figures[0].image_path == "figures/uploaded-manual/fig-001-01.png"


def test_cached_correct_png_is_reused(assets):
    source, doc, plan, native, catalog = assets
    figures, _, _ = OCRFigureProcessor(native, catalog, plan, sha256(plan)).process(source, doc)
    data = json.loads(plan.read_text())
    data["documents"][0]["crops"][0]["reference_image_sha256"] = figures[0].image_sha256
    plan.write_text(json.dumps(data))
    target = native.output_dir / figures[0].image_path
    before = target.stat().st_mtime_ns
    OCRFigureProcessor(native, catalog, plan, sha256(plan)).process(source, doc)
    assert target.stat().st_mtime_ns == before


def test_wrong_render_reference_fails_without_writing_an_unverified_asset(assets):
    source, doc, plan, native, catalog = assets
    data = json.loads(plan.read_text())
    data["documents"][0]["crops"][0]["reference_image_sha256"] = "f" * 64
    plan.write_text(json.dumps(data))
    with pytest.raises(IngestionError, match="render differs"):
        OCRFigureProcessor(native, catalog, plan, sha256(plan)).process(source, doc)
    assert not native.output_dir.exists()
