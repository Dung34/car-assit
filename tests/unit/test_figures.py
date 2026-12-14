"""PDF tự tạo: không gọi API, không dùng tài liệu VinFast."""

from dataclasses import replace
from unittest.mock import Mock

import pymupdf
import pytest

from src.core.config import FigureConfig, Settings, load_ingestion_config
from src.domain.documents import DocumentWriteResult
from src.domain.figures import (
    NO_VLM,
    Callout,
    Figure,
    FigureDescription,
    Icon,
    IconOccurrence,
)
from src.domain.ports import DocumentStore
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.figures.icons import (
    _distinct_words,
    build_icon_dictionary,
    find_icon_instances,
    link_icons_to_callouts,
)
from src.ingestion.figures.legend import (
    legend_after,
    match_callouts,
    page_rows,
    read_legend,
    step_caption_row,
)
from src.ingestion.figures.pdf import FigureProcessor
from src.ingestion.figures.regions import find_regions
from src.ingestion.pdf_layout import Table, analyze_page
from src.ingestion.pipeline import IngestionPipeline
from src.ingestion.wiring import build_ingestion, make_chunker

WEEK_1_HASH = "5c941c6d"  # Hash của snapshot tuần 1, evaluation đang gắn với giá trị này


def fake_store():
    store = Mock(spec=DocumentStore)

    def write(document, chunks, *, figures=(), icons=(), update_metadata=False):
        return DocumentWriteResult(document=document, chunks=chunks, status="stored")

    store.write.side_effect = write
    return store


@pytest.fixture
def figure_pdf(tmp_path):
    """Trang 1: hình vector nhãn A, B và một dấu nhỏ. Trang 2: chú giải, chỉ có A."""
    path = tmp_path / "figure.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        page.insert_text((50, 80), "Synthetic section text")
        shape = page.new_shape()
        shape.draw_circle((300, 300), 100)
        shape.finish(color=(0, 0, 0))
        shape.draw_circle((60, 700), 5)  # Nhỏ hơn min_size_pt
        shape.finish(color=(0, 0, 0))
        shape.commit()
        page.insert_text((240, 300), "A")
        page.insert_text((340, 300), "B")
        page = pdf.new_page(width=600, height=800)
        page.insert_text((50, 80), "A. Synthetic warning light")
        pdf.save(path)
    return path


def regions_of(page):
    return find_regions(page, analyze_page(page), FigureConfig())


def icon_png(variant=0):
    """PNG nhỏ có hình rõ như icon thật: vòng tròn hoặc dấu nhân."""
    size = 64
    samples = bytearray()
    for y in range(size):
        for x in range(size):
            ring = 12**2 < (x - 32) ** 2 + (y - 32) ** 2 < 26**2
            cross = abs(x - y) < 8 or abs(x + y - size) < 8
            dark = ring if variant == 0 else cross
            samples += bytes([0 if dark else 255] * 3)
    return pymupdf.Pixmap(pymupdf.csRGB, size, size, bytes(samples), False).tobytes("png")


def icon_table(page):
    """Trang có bảng ba cột, dựng sẵn `Table`: find_tables không bắt được khung PDF tự tạo."""
    rows = [
        (icon_png(), "Den xi-nhan trai", "Nhap nhay ben trai"),
        (icon_png(), "Den xi-nhan trai", "Lap lai dung icon"),
        (icon_png(1), "Den xi-nhan phai", "Nhap nhay ben phai"),
        (icon_png(1), "", ""),
    ]
    cells = []
    for index, (png, name, description) in enumerate(rows):
        y = 100 + 50 * index
        page.insert_image(pymupdf.Rect(78, y + 13, 102, y + 37), stream=png)
        if name:
            page.insert_text((125, y + 28), name, fontsize=10)
            page.insert_text((285, y + 28), description, fontsize=10)
        cells.append(
            [pymupdf.Rect(a, y, b, y + 50) for a, b in ((60, 120), (120, 280), (280, 540))]
        )
    has_icon = [[True, False, False] for _ in rows]
    table = Table(pymupdf.Rect(60, 100, 540, 100 + 50 * len(rows)), cells, has_icon)
    return replace(analyze_page(page), tables=[table])


def processor(tmp_path):
    return FigureProcessor(config=FigureConfig(enabled=True), output_dir=tmp_path / "processed")


def test_find_regions_keeps_vector_figure_and_drops_small_mark(figure_pdf):
    with pymupdf.open(figure_pdf) as pdf:
        regions = regions_of(pdf[0])
        assert regions_of(pdf[1]) == []
    assert len(regions) == 1
    assert regions[0].contains(pymupdf.Point(300, 300))


def test_match_callouts_reads_next_page_and_reports_missing_legend(figure_pdf):
    with pymupdf.open(figure_pdf) as pdf:
        region = regions_of(pdf[0])[0]
        callouts, issues = match_callouts(pdf[0].get_text("words"), read_legend(pdf, 1), region)
    assert [(c.label, c.text) for c in callouts] == [("A", "Synthetic warning light")]
    assert issues == ["label_without_legend:B"]


def test_ingest_keeps_image_and_makes_caption_chunk(tmp_path, figure_pdf, make_document):
    store = fake_store()
    chunker = FixedSizeChunker(figure_processing="test")
    pipeline = IngestionPipeline(store, chunker, figures=processor(tmp_path))
    pipeline.ingest(figure_pdf, make_document(figure_pdf))
    chunks = store.write.call_args.args[1]
    assert {c.chunk_config_hash for c in chunks} == {chunker.config_hash()}
    caption = chunks[-1]
    assert [c.chunker for c in chunks].count("figure_caption") == 1
    # Chunk chú thích: chữ nguồn, không có nhãn AI sinh
    assert caption.text.endswith("Chú giải hình:\nA. Synthetic warning light")
    assert "[Mô tả do AI sinh" not in caption.text
    (figure,) = store.write.call_args.kwargs["figures"]
    assert figure.status == "draft"
    assert figure.chunk_id == caption.chunk_id
    assert caption.page_start == figure.pdf_page
    assert (figure.vlm_model, figure.description.description_vi) == (NO_VLM, "")
    assert [(c.label, c.text) for c in figure.callouts] == [("A", "Synthetic warning light")]
    assert (tmp_path / "processed" / figure.image_path).stat().st_size > 0


def _legend_pdf(*pages: str) -> pymupdf.Document:
    pdf = pymupdf.open()
    for text in pages:
        page = pdf.new_page()
        for i, line in enumerate(text.splitlines()):
            page.insert_text((50, 60 + 14 * i), line, fontname="helv")
    return pdf


def test_read_legend_two_line_format_skips_page_numbers():
    pdf = _legend_pdf("1\nKhu vuc khoang lai\n1\nCong tac an toan\n2\nCong tac cua so\n3.\nGuong")
    assert read_legend(pdf, 1) == {"1": "Cong tac an toan", "2": "Cong tac cua so", "3": "Guong"}


def test_read_legend_ignores_numbered_steps_and_broken_runs():
    steps = "1. Bat cong tac khoi dong.\n2. Dam bao luoi gat khong bi dong bang.\n3. Nhan can gat."
    assert read_legend(_legend_pdf(steps), 1) == {}
    assert read_legend(_legend_pdf("2. Den pha\n3. Coi\nA. Den canh bao"), 1) == {
        "A": "Den canh bao"
    }


def test_labels_in_bitmap_take_page_legend_with_flag():
    region = pymupdf.Rect(0, 0, 100, 100)
    callouts, issues = match_callouts([], {}, region, page_legend={"1": "Cong tac", "2": "Coi"})
    assert [(c.label, c.text) for c in callouts] == [("1", "Cong tac"), ("2", "Coi")]
    assert issues == ["callouts_from_page_legend"]
    assert match_callouts([], {"1": "Cong tac"}, region) == ([], [])


def _row(x0, y0, text, x1=None):
    return (pymupdf.Rect(x0, y0, x1 or x0 + 150, y0 + 10), text)


def test_page_rows_merges_label_and_text_on_same_row():
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((50, 102), "1", fontname="helv")  # Nhãn lệch 2pt so với chữ, như sổ President
    page.insert_text((65, 100), "Cong tac an toan", fontname="helv")
    page.insert_text((300, 100), "Cot ben phai", fontname="helv")
    assert [text for _, text in page_rows(page)] == ["1 Cong tac an toan", "Cot ben phai"]


def test_step_caption_is_numbered_line_right_above_figure_in_same_column():
    region = pymupdf.Rect(270, 70, 500, 190)
    rows = [_row(40, 55, "1. Cot trai"), _row(270, 30, "Tieu de"), _row(270, 55, "■ 2. Mo nap")]
    assert step_caption_row(rows, region) == 2
    assert step_caption_row([_row(270, 55, "Tam giac canh bao")], region) is None
    assert step_caption_row([_row(270, 10, "1. Qua xa")], region) is None


def test_legend_after_follows_reading_order_across_pages():
    # Trang 1: hình ở cuối cột phải. Trang 2: chú giải ở đầu trang rồi tới một hình khác
    width = 540
    first = pymupdf.Rect(270, 220, 490, 330)
    legend = [_row(45, 45, "1 Den phanh"), _row(45, 55, "2 Den lui")]
    second = pymupdf.Rect(45, 210, 265, 330)
    next_page = ([*legend, _row(45, 335, "Diem nang xe")], [second])
    assert legend_after([], [first], first, width, next_page) == {
        "1": "Den phanh",
        "2": "Den lui",
    }
    # Chú giải đứng trước hình thuộc hình trước đó, không thuộc hình này
    assert legend_after(*next_page, second, width) == {}
    # Chú giải sau hình kế tiếp không thuộc hình đứng trước
    above, below = pymupdf.Rect(40, 50, 260, 150), pymupdf.Rect(40, 160, 260, 250)
    rows = [_row(40, 260, "1 Coi"), _row(40, 270, "2 Den")]
    assert legend_after(rows, [above, below], above, width) == {}
    assert legend_after(rows, [above, below], below, width) == {"1": "Coi", "2": "Den"}


def test_second_ingest_produces_identical_chunks(tmp_path, figure_pdf, make_document):
    store = fake_store()
    pipeline = IngestionPipeline(
        store, FixedSizeChunker(figure_processing="test"), figures=processor(tmp_path)
    )
    document = make_document(figure_pdf)
    first = pipeline.ingest(figure_pdf, document)
    second = pipeline.ingest(figure_pdf, document)
    assert first.chunks == second.chunks


def test_markdown_has_no_figures(tmp_path, markdown_file, make_document):
    store = fake_store()
    pipeline = IngestionPipeline(store, FixedSizeChunker(), figures=processor(tmp_path))
    result = pipeline.ingest(markdown_file, make_document(markdown_file))
    assert store.write.call_args.kwargs["figures"] == []
    assert all(c.chunker == "fixed" for c in result.chunks)


def _config(tmp_path, enabled):
    path = tmp_path / "config.yaml"
    path.write_text(
        f"ingestion:\n  figures:\n    enabled: {str(enabled).lower()}\n", encoding="utf-8"
    )
    return path


def test_disabled_figures_keep_week_1_chunk_hash(tmp_path):
    settings = Settings(_env_file=None, config_path=_config(tmp_path, False))
    assert make_chunker(settings).config_hash() == WEEK_1_HASH


def test_enabled_figures_change_chunk_hash(tmp_path):
    settings = Settings(_env_file=None, config_path=_config(tmp_path, True))
    assert make_chunker(settings).config_hash() != WEEK_1_HASH


def test_brochure_profile_skips_figure_stage(tmp_path):
    settings = Settings(_env_file=None, config_path=_config(tmp_path, True))
    store = Mock(spec=DocumentStore)
    assert build_ingestion(settings, store).figures is not None
    pipeline = build_ingestion(settings, store, brochure_reader=object())
    assert pipeline.figures is None  # VLM đã đọc ảnh trang ở bước parse


def test_only_fixed_chunker_is_supported(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("ingestion:\n  chunker: semantic\n", encoding="utf-8")
    with pytest.raises(ValueError, match="chunker"):
        load_ingestion_config(path)


def test_icon_dictionary_names_dedupes_and_drops_unnamed(tmp_path, pdf_file, make_document):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        instances = find_icon_instances(page, icon_table(page), render_dpi=200)
    assert len(instances) == 3  # Hàng không tên bị bỏ

    icons = build_icon_dictionary(instances, make_document(pdf_file), tmp_path)
    assert sorted(i.name_vi for i in icons) == ["Den xi-nhan phai", "Den xi-nhan trai"]
    left = next(i for i in icons if i.name_vi == "Den xi-nhan trai")
    assert left.description_vi == "Nhap nhay ben trai"
    assert len(left.occurrences) == 2  # Hai hàng cùng icon gộp làm một
    assert (tmp_path / left.image_path).stat().st_size > 0


def test_images_inside_table_are_not_figures():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        layout = icon_table(page)
        assert find_regions(page, layout, FigureConfig(min_size_pt=1)) == []


def test_warning_box_stays_out_of_adjacent_figure(tmp_path):
    path = tmp_path / "box.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=600, height=800)
        shape = page.new_shape()
        shape.draw_circle((300, 200), 90)
        shape.finish(color=(0, 0, 0))
        for y in (293, 320, 420):  # Hộp một cột, sát ngay dưới hình
            shape.draw_line((100, y), (500, y))
        for x in (100, 500):
            shape.draw_line((x, 293), (x, 420))
        shape.finish(color=(0, 0, 0), width=0.5)
        shape.commit()
        page.insert_text((110, 310), "WARNING")
        page.insert_text((110, 350), "Synthetic warning body")
        pdf.save(path)
    with pymupdf.open(path) as pdf:
        regions = regions_of(pdf[0])
    assert len(regions) == 1
    assert regions[0].y1 < 300


def _icon(name):
    occurrence = IconOccurrence(pdf_page=1, bbox=[0, 0, 1, 1], name_vi=name)
    return Icon(
        icon_id=f"d#{name}",
        doc_id="d",
        phash="0",
        image_path="x.png",
        name_vi=name,
        description_vi="",
        occurrences=[occurrence],
    )


def test_links_keep_left_and_right_apart():
    figure = Figure(
        figure_id="d#fig-001-01",
        doc_id="d",
        pdf_page=1,
        bbox=[0, 0, 1, 1],
        image_path="x.png",
        image_sha256="a" * 64,
        callouts=[
            Callout(label="U", text="Đèn chỉ thị xi-nhan trái"),
            Callout(label="K", text="Đèn chỉ thị xi-nhan phải"),
            Callout(label="L", text="Đèn chỉ thị đèn chiếu xa"),
            Callout(label="Q", text="Tổng quãng đường xe đã đi được"),
        ],
        description=FigureDescription(description_vi="Mô tả"),
        vlm_model="m",
        prompt_version="v",
    )
    icons = link_icons_to_callouts(
        [_icon("Bật đèn xi-nhan trái"), _icon("Chế độ chiếu xa"), _icon("Chế độ chiếu gần")],
        [figure],
    )
    assert [[r.label for r in i.callout_refs] for i in icons] == [["U"], ["L"], []]


def test_distinct_words_keep_direction():
    assert "trái" in _distinct_words("Đèn chỉ thị xi-nhan trái")
