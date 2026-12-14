"""Hình trong sách hướng dẫn HTML của om.vinfastauto.com (file gộp bởi `scripts.fetch_om`).

Hình là `<img>` trong đoạn `<p class="Image">`; số chú thích in sẵn trong ảnh. Chú giải là bảng
đứng ngay sau hình, mỗi dòng có ô đầu chỉ chứa một ảnh nhỏ in số và ô sau là tên bộ phận; dòng
thứ i ứng với số i. Đọc bằng code, không gọi VLM. Dùng chung cho bước tải ảnh và bước ingest.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser

from src.ingestion.normalize import normalize_text
from src.ingestion.parsers.om_html import _Bundle


@dataclass(frozen=True)
class LegendRow:
    badge_id: str  # id của ảnh in số
    badge_url: str
    text: str


@dataclass(frozen=True)
class OmFigure:
    article_id: str
    order: int  # Thứ tự trong mục, từ 1
    image_id: str
    url: str
    legend: list[LegendRow] = field(default_factory=list)

    @property
    def section_id(self) -> str:
        return f"om-{self.article_id}"


def clean_url(src: str) -> str:
    """Một số `src` của nguồn dính tiền tố đường dẫn nội bộ trước URL thật
    (vd. `../../5_HTML/https://om.vinfastauto.com/...png`): giữ từ `https://` cuối cùng."""
    start = src.rfind("https://")
    return src[start:] if start > 0 else src


def image_file(url: str) -> str:
    """Tên file lưu ảnh: phần cuối của đường dẫn URL (vd. item14117_14283.png)."""
    return url.split("?", 1)[0].split("#", 1)[0].rsplit("/", 1)[-1]


class _Figures(HTMLParser):
    """Hình và bảng chú giải của một `<article>`."""

    def __init__(self, article_id: str) -> None:
        super().__init__(convert_charrefs=True)
        self.article_id = article_id
        self.figures: list[OmFigure] = []
        self.icons: list[tuple[str, str]] = []  # (id, url) ảnh xen trong câu hoặc trong bảng
        self.in_image = False
        self.paragraph: list[tuple[str, str]] = []  # Ảnh của đoạn Image đang đọc
        self.last: list[tuple[str, str]] = []  # Ảnh của đoạn Image gần nhất, chờ bảng chú giải
        self.text = False  # Đã có chữ sau đoạn Image gần nhất: bảng sau đó không phải chú giải
        self.table_depth = 0
        self.rows: list[list[tuple[list[tuple[str, str]], str]]] | None = None
        self.cells: list[tuple[list[tuple[str, str]], str]] | None = None
        self.cell: tuple[list[tuple[str, str]], list[str]] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "p" and "Image" in (values.get("class") or "").split() and not self.table_depth:
            self.in_image = True
            self.paragraph = []
        elif tag == "img":
            image = (values.get("id") or "", clean_url(values.get("src") or ""))
            if not self.in_image and image[0] and image[1]:
                self.icons.append(image)
            if self.cell is not None:
                self.cell[0].append(image)
            elif self.in_image and image[1]:
                self.paragraph.append(image)
        elif tag == "table":
            self.table_depth += 1
            if self.table_depth == 1:
                self.rows = []
        elif tag == "tr" and self.table_depth == 1:
            self.cells = []
        elif tag in ("td", "th") and self.table_depth == 1:
            self.cell = ([], [])

    def handle_endtag(self, tag: str) -> None:
        if tag == "p" and self.in_image:
            self.in_image = False
            self._close_image()
        elif tag in ("td", "th") and self.cell is not None and self.cells is not None:
            images, parts = self.cell
            self.cells.append((images, " ".join("".join(parts).split())))
            self.cell = None
        elif tag == "tr" and self.cells is not None and self.rows is not None:
            self.rows.append(self.cells)
            self.cells = None
        elif tag == "table" and self.table_depth:
            self.table_depth -= 1
            if not self.table_depth:
                self._close_table()

    def handle_data(self, data: str) -> None:
        if self.cell is not None:
            self.cell[1].append(data)
        elif data.strip() and not self.in_image:
            self.text = True

    def _close_image(self) -> None:
        if not self.paragraph:
            return
        for image_id, url in self.paragraph:
            self.figures.append(OmFigure(self.article_id, len(self.figures) + 1, image_id, url))
        self.last, self.text = self.paragraph, False

    def _close_table(self) -> None:
        rows, self.rows = self.rows or [], None
        # Chú giải chỉ gắn khi đoạn Image ngay trước có đúng một ảnh và không có chữ xen giữa
        if len(self.last) != 1 or self.text:
            self.last = []
            return
        legend = []
        for cells in rows:
            if len(cells) < 2 or len(cells[0][0]) != 1 or cells[0][1] or not cells[1][1]:
                legend = []
                break
            (badge_id, badge_url), text = cells[0][0][0], cells[1][1]
            legend.append(LegendRow(badge_id, badge_url, normalize_text(text, "HTML legend")[0]))
        if legend:
            self.figures[-1] = OmFigure(
                self.article_id, self.figures[-1].order, *self.last[0], legend=legend
            )
        self.last = []


def read_figures(text: str) -> list[OmFigure]:
    """Mọi hình của file gộp theo thứ tự sách, kèm bảng chú giải nếu có."""
    bundle = _Bundle(text)
    bundle.feed(text)
    figures: list[OmFigure] = []
    for attrs, body in bundle.articles:
        parser = _Figures(str(attrs.get("data-id")))
        parser.feed(body)
        parser.close()
        figures += parser.figures
    return figures


def read_icons(text: str) -> dict[str, str]:
    """id → URL của mọi ảnh không thuộc hình (ảnh xen trong câu, ô bảng); id khớp mã
    `[biểu tượng:id]` trong chữ của parser."""
    bundle = _Bundle(text)
    bundle.feed(text)
    icons: dict[str, str] = {}
    for attrs, body in bundle.articles:
        parser = _Figures(str(attrs.get("data-id")))
        parser.feed(body)
        parser.close()
        icons.update(parser.icons)
    return icons
