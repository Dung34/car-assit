"""Render the selected v12 OCR crop coordinates through the common Figure contract."""

import hashlib
import json
import re
from pathlib import Path

import pymupdf

from src.core.files import atomic_write
from src.core.files import checksum_file as sha256
from src.domain.figures import Figure, FigureDescription
from src.ingestion.errors import IngestionError

CROP_PLAN = Path("reviewed/ocr/crops.json")  # Tương đối với DATA_DIR
PLAN_SHA256 = "a448856b6efe28de2e5ddebea6ade04943c7357f0d986541473bca09c5f6eac9"


def crop_plan(documents, figures, render_clips=None):
    """Export selected bounds for registration; no local OCR run paths are required."""
    render_clips = render_clips or {}
    return {
        "schema_version": 1,
        "recipe": "old-pdf-cutter-ocr-filter-v12",
        "render_dpi": 200,
        "documents": [
            {
                "source_sha256": doc.checksum_sha256,
                "doc_id": doc.doc_id,
                "page_count": count,
                "crops": [
                    {
                        "name": Path(f["image_path"]).stem,
                        "pdf_page": f["pdf_page"],
                        "bbox": f["bbox"],
                        "reference_image_sha256": f["image_sha256"],
                        **(
                            {"clip": render_clips[f["figure_id"]]}
                            if f["figure_id"] in render_clips
                            else {}
                        ),
                    }
                    for f in figures
                    if f["doc_id"] == doc.doc_id
                ],
            }
            for doc, count in documents
        ],
    }


class OCRFigureProcessor:
    """Native PDF/HTML delegate unchanged; registered OCR always uses local PNG crops."""

    def __init__(self, native, catalog, plan_path: Path, expected_sha256=PLAN_SHA256):
        self.native = native
        self.catalog = catalog
        self.plan_path = Path(plan_path)
        self.expected_sha256 = expected_sha256

    def process(self, path, document, **kwargs):
        source_validated = kwargs.pop("source_validated", False)
        if self.catalog.entry_for(document) is None:
            return self.native.process(path, document, **kwargs)
        if not source_validated and sha256(path) != document.checksum_sha256:
            raise IngestionError("OCR crop PDF checksum mismatch")
        if sha256(self.plan_path) != self.expected_sha256:
            raise IngestionError("OCR crop plan checksum mismatch")
        plan = json.loads(self.plan_path.read_text(encoding="utf-8"))
        if plan.get("schema_version") != 1 or plan.get("render_dpi") != 200:
            raise IngestionError("Unsupported OCR crop plan")
        entries = [e for e in plan["documents"] if e["source_sha256"] == document.checksum_sha256]
        if len(entries) != 1:
            raise IngestionError("Register the selected OCR crop plan for this PDF first")
        entry = entries[0]
        figures = []
        seen = set()
        with pymupdf.open(path) as pdf:
            if len(pdf) != entry["page_count"]:
                raise IngestionError("OCR crop page count mismatch")
            # Validate the complete plan before writing assets.
            for crop in entry["crops"]:
                name, number = crop["name"], crop["pdf_page"]
                if (
                    not re.fullmatch(r"fig-\d{3}-\d{2,}", name)
                    or name in seen
                    or not 1 <= number <= len(pdf)
                    or not name.startswith(f"fig-{number:03}-")
                ):
                    raise IngestionError("Invalid OCR crop identity")
                seen.add(name)
                box = pymupdf.Rect(crop["bbox"])
                clip = pymupdf.Rect(crop.get("clip", crop["bbox"]))
                if (
                    box.is_empty
                    or clip.is_empty
                    or clip.is_infinite
                    or not (box + (-0.36, -0.36, 0.36, 0.36)).contains(clip)
                    or box.is_infinite
                    or not (pdf[number - 1].rect + (-0.36, -0.36, 0.36, 0.36)).contains(box)
                ):
                    raise IngestionError("OCR crop lies outside its source page")
            for crop in entry["crops"]:
                relative = f"figures/{document.doc_id}/{crop['name']}.png"
                target = self.native.output_dir / relative
                if not target.is_file() or sha256(target) != crop["reference_image_sha256"]:
                    png = (
                        pdf[crop["pdf_page"] - 1]
                        .get_pixmap(
                            dpi=200, clip=pymupdf.Rect(crop.get("clip", crop["bbox"])), alpha=False
                        )
                        .tobytes("png")
                    )

                    if hashlib.sha256(png).hexdigest() != crop["reference_image_sha256"]:
                        raise IngestionError(
                            f"OCR render differs from selected crop: {crop['name']}"
                        )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write(target, png)
                figures.append(
                    Figure(
                        figure_id=f"{document.doc_id}#{crop['name']}",
                        doc_id=document.doc_id,
                        pdf_page=crop["pdf_page"],
                        bbox=crop["bbox"],
                        image_path=relative,
                        image_sha256=sha256(target),
                        description=FigureDescription(description_vi=""),
                        status="draft",
                        vlm_model="none",
                        prompt_version="none",
                        chunk_id=None,
                        callout_issues=["ocr_caption_unverified"],
                    )
                )
        # Source diagrams remain assets; no invented caption/callout or searchable chunk.
        return figures, [], []
