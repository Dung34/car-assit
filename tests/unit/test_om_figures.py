"""Hình và bảng chú giải của sách HTML om.vinfastauto.com."""

import pytest

from src.core.config import FigureConfig
from src.domain.figures import NO_VLM, Figure, FigureDescription
from src.ingestion.figures.om_html import clean_url, image_file, read_figures
from src.ingestion.figures.pdf import FigureProcessor

BASE = "https://om.example/assets/images"


def _img(name: str) -> str:
    return f'<img id="{name}" src="{BASE}/{name}.png" alt="inline Rectangle" />'


def _legend(*rows: tuple[str, str]) -> str:
    cells = "".join(
        f'<tr><td><p class="Detail">{_img(badge)}</p></td><td><p class="Detail">{text}</p></td>'
        "<td></td></tr>"
        for badge, text in rows
    )
    return f'<p class="Table"></p><table class="my-table"><tbody>{cells}</tbody></table>'


def _bundle(*articles: tuple[str, str]) -> str:
    return "".join(
        f'<article data-id="{aid}" data-chapter="C" data-title="T">\n{body}\n</article>\n'
        for aid, body in articles
    )


HTML = _bundle(
    (
        "100",
        f'<p class="Detail-Heading">Tổng quan</p><p class="Image">{_img("car")}</p>'
        + _legend(("b1", "Cổng sạc"), ("b2", "Ăng-ten"))
        + f'<p class="Image">{_img("seat")}</p><p class="Detail">Chữ xen giữa</p>'
        + _legend(("b1", "Không phải chú giải"))
        + f'<p class="Image">{_img("left")}{_img("right")}</p>'
        + _legend(("b1", "Hai ảnh: không rõ của hình nào")),
    ),
    ("200", f'<p class="Image">{_img("door")}</p>' + _legend(("b2", "Lệch thứ tự"))),
    ("300", f'<p class="Image">{_img("seat2")}</p>' + _legend(("b1", "Ghế"), ("b2", "Tựa"))),
)


def test_read_figures_attaches_legend_table_right_after_single_image():
    figures = read_figures(HTML)
    assert [(f.section_id, f.order, f.image_id) for f in figures] == [
        ("om-100", 1, "car"),
        ("om-100", 2, "seat"),
        ("om-100", 3, "left"),
        ("om-100", 4, "right"),
        ("om-200", 1, "door"),
        ("om-300", 1, "seat2"),
    ]
    car, seat, left, right, door, _ = figures
    assert [(r.badge_id, r.text) for r in car.legend] == [("b1", "Cổng sạc"), ("b2", "Ăng-ten")]
    assert seat.legend == [] and left.legend == [] and right.legend == []
    assert [r.text for r in door.legend] == ["Lệch thứ tự"]
    assert image_file(f"{BASE}/car.png?v=2") == "car.png"
    assert clean_url(f"../../5_HTML/{BASE}/car.png") == f"{BASE}/car.png"


def test_html_figures_numbered_by_row_and_badges_checked(tmp_path, make_document):
    raw = tmp_path / "raw"
    path = raw / "fx-manual-vi.html"
    images = raw / "fx-manual-vi" / "images"
    images.mkdir(parents=True)
    path.write_text(HTML, encoding="utf-8")
    for name in ("car", "seat", "left", "right", "door", "seat2"):
        (images / f"{name}.png").write_bytes(f"png-{name}".encode())
    (images / "b1.png").write_bytes(b"badge-1")
    (images / "b2.png").write_bytes(b"badge-2")
    processor = FigureProcessor(
        config=FigureConfig(enabled=True), output_dir=tmp_path / "processed"
    )
    document = make_document(path, format="html")
    figures, chunks, icons = processor.process(
        path, document, config_hash="0000000h".replace("h", "a"), start_seq=7
    )
    assert icons == []
    by_id = {f.figure_id.split("#")[1]: f for f in figures}
    car = by_id["om-100-01"]
    # Chỉ hình có chú giải mới có chunk; chunk cùng mục với hình
    assert len(chunks) == sum(1 for f in figures if f.callouts)
    caption = next(c for c in chunks if c.chunk_id == car.chunk_id)
    assert (caption.seq, caption.section_id) == (7, "om-100")
    assert caption.chunker == "figure_caption"
    assert caption.text.endswith("Chú giải hình:\n1. Cổng sạc\n2. Ăng-ten")
    assert by_id["om-200-01"].chunk_id is None
    assert (car.section_id, car.pdf_page, car.bbox, car.vlm_model) == ("om-100", None, None, NO_VLM)
    assert [(c.label, c.text) for c in car.callouts] == [("1", "Cổng sạc"), ("2", "Ăng-ten")]
    assert car.callout_issues == ["callouts_from_html_table"]
    assert (tmp_path / "processed" / car.image_path).read_bytes() == b"png-car"
    # Ảnh số "2" thường ở dòng 2; bảng có nó ở dòng 1 thì không gán chú giải cho hình đó
    door = by_id["om-200-01"]
    assert (door.callouts, door.callout_issues) == ([], ["badge_order_mismatch"])
    assert by_id["om-100-02"].callouts == []


def test_missing_image_is_skipped(tmp_path, make_document):
    path = tmp_path / "fx-manual-vi.html"
    path.write_text(HTML, encoding="utf-8")
    processor = FigureProcessor(
        config=FigureConfig(enabled=True), output_dir=tmp_path / "processed"
    )
    figures, _, _ = processor.process(
        path, make_document(path, format="html"), config_hash="h", start_seq=0
    )
    assert figures == []


def test_figure_needs_exactly_one_place():
    common = {
        "figure_id": "d#x",
        "doc_id": "d",
        "image_path": "x.png",
        "image_sha256": "0" * 64,
        "description": FigureDescription(description_vi=""),
        "vlm_model": NO_VLM,
        "prompt_version": NO_VLM,
    }
    Figure(**common, section_id="om-1")
    Figure(**common, pdf_page=3, bbox=[0, 0, 1, 1])
    for bad in ({}, {"pdf_page": 3, "bbox": [0, 0, 1, 1], "section_id": "om-1"}, {"pdf_page": 3}):
        with pytest.raises(ValueError):
            Figure(**common, **bad)
