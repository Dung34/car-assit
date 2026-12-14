"""Tìm hình trong PDF, giữ ảnh gốc, ghép nhãn với chú giải bằng code (docs/DATA.md mục 5).

Thứ tự: tìm vùng (`regions`) → render PNG → ghép nhãn (`legend`) → chunk `figure_caption` cho hình
có chữ nguồn. Không gọi VLM; chunk hình nằm riêng, không trộn vào chunk text của tài liệu.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from src.core.config import FigureConfig
from src.domain.documents import Chunk, Document, ParsedDocument, SourceFormat
from src.domain.figures import (
    BADGE_MISMATCH,
    FIGURE_CAPTION_CHUNKER,
    HTML_LEGEND,
    NO_VLM,
    STEP_CAPTION,
    Callout,
    Figure,
    FigureDescription,
    Icon,
    inline_icon_path,
)
from src.ingestion.figures.icons import (
    IconInstance,
    build_icon_dictionary,
    find_icon_instances,
    link_icons_to_callouts,
)
from src.ingestion.figures.legend import (
    Row,
    labels_in,
    legend_after,
    match_callouts,
    numbered,
    page_rows,
    read_legend,
    step_caption_row,
    step_detail,
    title_above,
)
from src.ingestion.figures.om_html import image_file, read_figures, read_icons
from src.ingestion.figures.regions import find_regions
from src.ingestion.pdf_layout import analyze_page, clip, grow

logger = logging.getLogger(__name__)

PROCESSING_VERSION = "figure-v3"  # Đổi cách tìm hoặc tạo chunk thì tăng để ra config hash mới


def caption_text(header: str, figure: Figure, title: str = "", detail: str = "") -> str:
    """Chữ của chunk `figure_caption`: ngữ cảnh mục, tiêu đề hình, chú giải; toàn chữ nguồn."""
    lines = list(dict.fromkeys(line for line in header.split("\n") if line.strip()))
    if STEP_CAPTION in figure.callout_issues:
        step = figure.callouts[0]
        lines.append(f"Hình minh họa bước {step.label}: {step.text}")
        if detail:
            lines.append(detail)
        return "\n".join(lines)
    if title and title not in lines:
        lines.append(f"Hình: {title}")
    lines.append("Chú giải hình:")
    lines += [f"{c.label}. {c.text}" for c in figure.callouts]
    return "\n".join(lines)


@dataclass(frozen=True)
class _Extracted:
    """Một vùng hình đã render và lưu PNG."""

    figure_id: str
    pdf_page: int
    bbox: list[float]
    image_path: str
    sha256: str
    callouts: list[Callout]
    issues: list[str]
    title: str = ""  # Dòng tiêu đề sát trên hình (vd. `CÁC VỊ TRÍ QUAN TRỌNG…`), nếu có
    step_detail: str = ""  # Hình minh họa bước: câu hướng dẫn ngay sau dòng `N. …`


@dataclass(frozen=True)
class FigureProcessor:
    """Một bộ xử lý cho mọi PDF."""

    config: FigureConfig
    output_dir: Path  # DATA_DIR/processed

    def _extract(
        self, path: Path, document: Document
    ) -> tuple[list[_Extracted], list[IconInstance]]:
        extracted, icons = [], []
        with pymupdf.open(path) as pdf:
            pages = []
            for page in pdf:
                layout = analyze_page(page)
                icons += find_icon_instances(page, layout, self.config.render_dpi)
                pages.append((page, layout, find_regions(page, layout, self.config)))
            rows = [
                page_rows(page) if regions or (i and pages[i - 1][2]) else []
                for i, (page, _, regions) in enumerate(pages)
            ]
            # Dòng chú thích bước của mỗi hình (chỉ hình không có nhãn số trong lớp chữ)
            captions = [
                {
                    order: step_caption_row(rows[i], region)
                    for order, region in enumerate(regions)
                    if not labels_in(layout.words, region)
                }
                for i, (_, layout, regions) in enumerate(pages)
            ]

            def free_rows(i: int) -> list[Row]:
                used = {row for row in captions[i].values() if row is not None}
                return [row for j, row in enumerate(rows[i]) if j not in used]

            for i, (page, layout, regions) in enumerate(pages):
                if not regions:
                    continue
                pdf_page = i + 1
                legend = read_legend(pdf, pdf_page)
                next_page = (free_rows(i + 1), pages[i + 1][2]) if i + 1 < len(pages) else None
                for order, region in enumerate(regions, start=1):
                    area = clip(grow(region, self.config.bbox_padding_pt), page.rect)
                    png = page.get_pixmap(dpi=self.config.render_dpi, clip=area).tobytes("png")
                    name = f"fig-{pdf_page:03d}-{order:02d}"
                    relative = f"figures/{document.doc_id}/{name}.png"
                    target = self.output_dir / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(png)
                    caption = captions[i].get(order - 1)
                    title, detail = title_above(rows[i], region, caption), ""
                    if caption is not None:
                        detail = step_detail(rows[i], caption, regions)
                        match = numbered(rows[i][caption][1])
                        callouts = [Callout(label=match[1], text=match[2].strip())]
                        issues = [STEP_CAPTION]
                    else:
                        bitmap = sum(
                            (im & region).get_area()
                            for im in layout.images
                            if im.intersects(region)
                        )
                        callouts, issues = match_callouts(
                            layout.words,
                            legend,
                            region,
                            page_legend=legend_after(
                                free_rows(i), regions, region, page.rect.width, next_page
                            )
                            if bitmap * 2 >= region.get_area()
                            else None,
                        )
                    extracted.append(
                        _Extracted(
                            figure_id=f"{document.doc_id}#{name}",
                            pdf_page=pdf_page,
                            bbox=[round(value, 2) for value in region],
                            image_path=relative,
                            sha256=hashlib.sha256(png).hexdigest(),
                            callouts=callouts,
                            issues=issues,
                            title=title,
                            step_detail=detail,
                        )
                    )
        return extracted, icons

    def _html_figures(self, path: Path, document: Document) -> list[Figure]:
        """Hình sách HTML (`figures/om_html`), ảnh lấy từ `raw/<doc_id>/images/` do fetch_om tải.

        Không gọi VLM. Dòng thứ i của bảng chú giải là số i. Ảnh số được kiểm tra: mỗi ảnh (theo
        SHA-256) lấy thứ tự dòng hay gặp nhất trong tài liệu làm chuẩn; bảng có ảnh lệch chuẩn
        (vd. bảng nối tiếp bắt đầu từ số 2) thì bỏ chú giải của hình đó.
        """
        folder = path.parent / document.doc_id / "images"
        text = path.read_text(encoding="utf-8")
        found = read_figures(text)
        for icon_id, url in read_icons(text).items():
            source = folder / image_file(url)
            if source.suffix == ".png" and source.is_file():
                target = self.output_dir / inline_icon_path(document.doc_id, icon_id)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read_bytes())

        def digest(url: str) -> str | None:
            file = folder / image_file(url)
            return hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else None

        badges = [[digest(row.badge_url) for row in figure.legend] for figure in found]
        seen: dict[str, Counter[int]] = {}
        for hashes in badges:
            for i, value in enumerate(hashes, start=1):
                if value is not None:
                    seen.setdefault(value, Counter())[i] += 1
        usual = {value: rows.most_common(1)[0][0] for value, rows in seen.items()}
        figures, missing = [], 0
        for figure, hashes in zip(found, badges, strict=True):
            source = folder / image_file(figure.url)
            if not source.is_file():
                missing += 1
                continue
            data = source.read_bytes()
            name = f"{figure.section_id}-{figure.order:02d}"
            relative = f"figures/{document.doc_id}/{name}{source.suffix}"
            target = self.output_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            callouts, issues = [], []
            if hashes and all(
                h is not None and usual[h] == i for i, h in enumerate(hashes, start=1)
            ):
                callouts = [
                    Callout(label=str(i), text=row.text)
                    for i, row in enumerate(figure.legend, start=1)
                ]
                issues = [HTML_LEGEND]
            elif hashes:
                issues = [BADGE_MISMATCH]
            figures.append(
                Figure(
                    figure_id=f"{document.doc_id}#{name}",
                    doc_id=document.doc_id,
                    section_id=figure.section_id,
                    image_path=relative,
                    image_sha256=hashlib.sha256(data).hexdigest(),
                    callouts=callouts,
                    callout_issues=issues,
                    description=FigureDescription(description_vi=""),
                    vlm_model=NO_VLM,
                    prompt_version=NO_VLM,
                )
            )
        if missing:
            logger.warning(
                "%s: %d hình chưa có ảnh trong %s; chạy fetch_om --images-only",
                document.doc_id,
                missing,
                folder,
            )
        return figures

    def process(
        self,
        path: Path,
        document: Document,
        *,
        config_hash: str,
        start_seq: int,
        parsed: ParsedDocument | None = None,
    ) -> tuple[list[Figure], list[Chunk], list[Icon]]:
        """Trả hình, chunk riêng của hình và từ điển icon; không ghi DB, chỉ ghi PNG.

        Hình có chú giải (hoặc chú thích bước) được một chunk `figure_caption` gồm ngữ cảnh mục
        trong `parsed` và chú giải; `Figure.chunk_id` trỏ tới chunk đó. Hình không có chữ nguồn
        thì không có chunk (`chunk_id=None`).
        """
        captions = _Captions(document, config_hash, start_seq, parsed)
        if document.format == SourceFormat.HTML:
            return captions.attach(self._html_figures(path, document)), captions.chunks, []
        if document.format != SourceFormat.PDF:
            return [], [], []
        extracted, instances = self._extract(path, document)
        figures = captions.attach(
            [
                Figure(
                    figure_id=item.figure_id,
                    doc_id=document.doc_id,
                    pdf_page=item.pdf_page,
                    bbox=item.bbox,
                    image_path=item.image_path,
                    image_sha256=item.sha256,
                    callouts=item.callouts,
                    callout_issues=item.issues,
                    description=FigureDescription(description_vi=""),
                    vlm_model=NO_VLM,
                    prompt_version=NO_VLM,
                )
                for item in extracted
            ],
            extracted,
        )
        icons = link_icons_to_callouts(
            build_icon_dictionary(instances, document, self.output_dir), figures
        )
        return figures, captions.chunks, icons


class _Captions:
    """Tạo chunk `figure_caption` cho hình có chữ nguồn và gắn `chunk_id` vào hình."""

    def __init__(
        self, document: Document, config_hash: str, start_seq: int, parsed: ParsedDocument | None
    ) -> None:
        self.document, self.config_hash, self.start_seq = document, config_hash, start_seq
        pages = parsed.pages if parsed else []
        self._by_page = {p.page: p for p in pages if p.page is not None}
        self._by_section = {p.section_id: p for p in pages if p.section_id}
        self.chunks: list[Chunk] = []

    def _header(self, figure: Figure) -> tuple[str, list[str]]:
        if figure.section_id is not None:
            page = self._by_section.get(figure.section_id)
            path = page.section_path if page else [self.document.title]  # Citation cần mục
            return " › ".join(x for x in path if x), path
        page = self._by_page.get(figure.pdf_page)
        if page is None:
            return "", []
        # Header khối đầu tiên có ngữ cảnh; không có thì dòng đầu trang (tên chương), bỏ số trang
        header = next((b.header for b in page.blocks if b.header.strip()), "")
        if not header and page.text.strip():
            header = re.sub(r"^\d+\s*\|?\s*", "", page.text.strip().split("\n", 1)[0])
        return header, []

    def attach(
        self, figures: list[Figure], extracted: list[_Extracted] | None = None
    ) -> list[Figure]:
        out = []
        for i, figure in enumerate(figures):
            if not figure.callouts:
                out.append(figure)
                continue
            item = extracted[i] if extracted else None
            header, path = self._header(figure)
            seq = self.start_seq + len(self.chunks)
            chunk_id = f"{self.document.doc_id}#{self.config_hash}#{seq:05d}"
            self.chunks.append(
                Chunk(
                    chunk_id=chunk_id,
                    doc_id=self.document.doc_id,
                    seq=seq,
                    text=caption_text(
                        header,
                        figure,
                        item.title if item else "",
                        item.step_detail if item else "",
                    ),
                    page_start=figure.pdf_page,
                    page_end=figure.pdf_page,
                    section_path=path,
                    section_id=figure.section_id,
                    chunker=FIGURE_CAPTION_CHUNKER,
                    chunk_config_hash=self.config_hash,
                    doc_type=self.document.doc_type,
                    model=self.document.model,
                    model_year=self.document.model_year,
                    language=self.document.language,
                )
            )
            out.append(figure.model_copy(update={"chunk_id": chunk_id}))
        return out
