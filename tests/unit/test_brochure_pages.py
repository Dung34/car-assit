"""Đầu vào PDF và chất lượng lớp chữ của luồng brochure."""

import struct

import pymupdf
import pytest

from src.ingestion.brochure.pages import BrochureError, inspect_pdf, render_page, text_quality


def _pdf(path, *, text: str | None = None, image: bool = False, **save) -> None:
    document = pymupdf.open()
    page = document.new_page(width=600, height=400)
    if text:
        page.insert_text((40, 60), text, fontsize=11)
    if image:
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
        pixmap.set_rect(pixmap.irect, (200, 30, 30))
        page.insert_image(page.rect, pixmap=pixmap)
    document.save(path, **save)


def test_clean_vietnamese_text_scores_high():
    assert text_quality("Khoảng sáng gầm xe không tải (mm): 175 – NEDC ₫") == 1.0


@pytest.mark.parametrize(
    "garbage",
    ["Dµi x Réng x Cao ®­êng ¸p dông µ¸", " abc", "Gi�� b�n"],
)
def test_broken_font_mapping_scores_low(garbage):
    assert text_quality(garbage) < 0.97


def test_text_page_has_usable_layer(tmp_path):
    path = tmp_path / "text.pdf"
    _pdf(path, text="Chieu dai co so (mm) 2.075 - Cong suat toi da (kW) 30")
    page = inspect_pdf(path).pages[0]
    assert page.number == 1
    assert page.has_text_layer


def test_flattened_page_has_no_text_layer(tmp_path):
    path = tmp_path / "image.pdf"
    _pdf(path, image=True)
    brochure = inspect_pdf(path)
    assert len(brochure.sha256) == 64
    assert not brochure.pages[0].has_text_layer


def test_rejects_encrypted_pdf(tmp_path):
    path = tmp_path / "locked.pdf"
    _pdf(
        path,
        text="secret",
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="u",
        owner_pw="o",
    )
    with pytest.raises(BrochureError, match="mật khẩu"):
        inspect_pdf(path)


def test_rejects_non_pdf_and_page_limit(tmp_path, monkeypatch):
    fake = tmp_path / "fake.pdf"
    fake.write_text("not a pdf")
    with pytest.raises(BrochureError):
        inspect_pdf(fake)
    path = tmp_path / "ok.pdf"
    _pdf(path, text="x" * 30)
    monkeypatch.setattr("src.ingestion.brochure.pages.MAX_PAGES", 0)
    with pytest.raises(BrochureError, match="trang"):
        inspect_pdf(path)


def test_render_caps_long_side(tmp_path):
    path = tmp_path / "render.pdf"
    _pdf(path, image=True)
    png = render_page(path, 1, max_side=900)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", png[16:24])
    assert max(width, height) == 900
