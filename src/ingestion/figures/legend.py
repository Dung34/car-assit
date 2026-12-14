"""Đọc chữ quanh hình trong PDF: chú giải, tiêu đề, chú thích bước; ghép nhãn với chú giải.

Toàn bộ làm bằng code nên kết quả là chữ nguồn (docs/DATA.md mục 5).
"""

from __future__ import annotations

import re
from collections import Counter

import pymupdf

from src.domain.figures import PAGE_LEGEND, Callout
from src.ingestion.normalize import normalize_text
from src.ingestion.pdf_layout import LABEL, LEGEND

LABEL_LINE = re.compile(r"^([A-Z]|\d{1,2})\.?$")  # Nhãn chú giải đứng riêng một dòng
# Dòng đã ghép theo vị trí (`page_rows`): nhãn số và nội dung cùng hàng, có thể không có dấu chấm
ROW_LEGEND = re.compile(r"^(\d{1,2})\.?\s+(\D.*)$")
LEGEND_ENTRY_MAX_CHARS = 80  # Mục chú giải là cụm danh từ ngắn; dài hơn thường là câu hướng dẫn
TITLE_GAP_PT = 40  # Tiêu đề hình nằm sát trên hình trong khoảng này
TITLE_MAX_CHARS = 90
STEP_CAPTION_GAP_PT = 20  # Dòng "N. …" cách mép trên hình không quá khoảng này là chú thích bước
ROW_GAP_PT = 20  # Hai đoạn chữ cùng hàng cách nhau ít hơn khoảng này thì ghép thành một dòng


def _legend_entries(
    lines: list[str], page_number: int | None = None, *, rows: bool = False
) -> dict[str, str]:
    """Mục `X. nội dung` (một dòng) hoặc `X`/`X.` rồi nội dung ở dòng sau; nhãn lặp lấy lần đầu.
    `rows`: dòng ghép theo vị trí, nhận thêm `N nội dung` không có dấu chấm."""
    found: dict[str, str] = {}
    for i, line in enumerate(lines):
        if (match := LEGEND.match(line)) or (rows and (match := ROW_LEGEND.match(line))):
            label, entry = match[1], match[2].strip()
        elif (
            not rows  # Dòng ghép theo vị trí đã gộp nhãn với nội dung
            and (match := LABEL_LINE.match(line))
            and i + 1 < len(lines)
            and not LABEL_LINE.match(lines[i + 1])
        ):
            label, entry = match[1], lines[i + 1]
        else:
            continue
        if label == str(page_number) and i in (0, len(lines) - 1):
            continue  # Số trang in ở dòng đầu hoặc cuối trang
        found.setdefault(label, entry)
    return found


def _keep_legend(found: dict[str, str]) -> dict[str, str]:
    """Nhãn số chỉ giữ dãy liên tiếp từ 1; dãy mà đa số mục là câu văn (kết thúc bằng dấu chấm
    hoặc dài) là danh sách bước, không phải chú giải. Nhãn chữ giữ nguyên."""
    run = []
    while str(len(run) + 1) in found:
        run.append(str(len(run) + 1))
    steps = sum(found[k].endswith(".") or len(found[k]) > LEGEND_ENTRY_MAX_CHARS for k in run)
    numbers = run if steps * 2 <= len(run) else []
    return {k: v for k, v in found.items() if k in numbers or not k.isdigit()}


def read_legend(pdf: pymupdf.Document, pdf_page: int) -> dict[str, str]:
    """Chú giải ở trang có hình và trang kế tiếp, dùng cho nhãn số có trong lớp chữ của hình.

    Nhận kiểu một dòng và kiểu hai dòng (như sổ tay President); bỏ số trang.
    """
    found: dict[str, str] = {}
    for index in (pdf_page - 1, pdf_page):
        if index >= len(pdf):
            break
        text, _ = normalize_text(pdf[index].get_text(), f"PDF page {index + 1}")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        for label, entry in _legend_entries(lines, index + 1).items():
            found.setdefault(label, entry)
    return _keep_legend(found)


Row = tuple[pymupdf.Rect, str]


def page_rows(page: pymupdf.Page) -> list[Row]:
    """Dòng chữ kèm vị trí; các đoạn cùng hàng sát nhau (vd. `1` và nội dung) ghép thành một."""
    lines = [
        (pymupdf.Rect(line["bbox"]), "".join(span["text"] for span in line["spans"]).strip())
        for block in page.get_text("dict")["blocks"]
        for line in block.get("lines", [])
    ]
    rows: list[tuple[pymupdf.Rect, list[str]]] = []
    for rect, text in sorted((x for x in lines if x[1]), key=lambda x: x[0].x0):
        for i, (row, parts) in enumerate(rows):
            overlap = min(row.y1, rect.y1) - max(row.y0, rect.y0)
            if (
                overlap >= 0.5 * min(row.height, rect.height)
                and -1 <= rect.x0 - row.x1 < ROW_GAP_PT
            ):
                rows[i] = (row | rect, [*parts, text])
                break
        else:
            rows.append((pymupdf.Rect(rect), [text]))
    page_label = f"PDF page {page.number + 1}"
    return [
        (rect, normalize_text(" ".join(parts), page_label)[0])
        for rect, parts in sorted(rows, key=lambda r: (r[0].y0, r[0].x0))
    ]


def _same_column(a: pymupdf.Rect, b: pymupdf.Rect) -> bool:
    return a.x0 < b.x1 and a.x1 > b.x0


def numbered(text: str) -> re.Match[str] | None:
    """`N. nội dung`, bỏ ký hiệu đầu dòng (■, ►) nếu có."""
    match = LEGEND.match(text.lstrip("■►• ").strip())
    return match if match and match[1].isdigit() else None


def step_caption_row(rows: list[Row], region: pymupdf.Rect) -> int | None:
    """Chỉ số dòng `N. nội dung` nằm sát ngay trên hình, cùng cột: hình minh họa bước/mục N."""
    near = [
        i
        for i, (rect, _) in enumerate(rows)
        if region.y0 - STEP_CAPTION_GAP_PT <= rect.y1 <= region.y0 + 2
        and _same_column(rect, region)
    ]
    if not near:
        return None
    i = max(near, key=lambda i: rows[i][0].y1)  # Dòng gần hình nhất
    return i if numbered(rows[i][1]) else None


def title_above(rows: list[Row], region: pymupdf.Rect, caption: int | None) -> str:
    """Dòng ngắn không đánh số sát trên hình, cùng cột: tiêu đề hình; không có thì rỗng."""
    near = [
        (rect, text)
        for j, (rect, text) in enumerate(rows)
        if j != caption
        and region.y0 - TITLE_GAP_PT <= rect.y1 <= region.y0 + 2
        and _same_column(rect, region)
        and len(text) <= TITLE_MAX_CHARS
        and not numbered(text)
    ]
    return max(near, key=lambda row: row[0].y1)[1] if near else ""


def step_detail(rows: list[Row], caption: int, regions: list[pymupdf.Rect]) -> str:
    """Câu hướng dẫn của bước: dòng đầu tiên sau dòng `N. …`, cùng cột, không thuộc hình nào,
    không phải bước khác."""
    head = rows[caption][0]
    for rect, text in rows[caption + 1 :]:
        if rect.y0 < head.y1 or not _same_column(rect, head):
            continue
        if any(rect.intersects(r) for r in regions):
            continue
        return "" if numbered(text) else text
    return ""


def legend_after(
    rows: list[Row],
    regions: list[pymupdf.Rect],
    region: pymupdf.Rect,
    width: float,
    next_page: tuple[list[Row], list[pymupdf.Rect]] | None = None,
) -> dict[str, str]:
    """Chú giải của hình: các dòng đi sau hình theo thứ tự đọc (trang → cột → từ trên xuống),
    tới hình kế tiếp; xét trang này và trang sau. Chú giải đứng trước hình thuộc hình trước đó.
    `rows` đã bỏ các dòng là chú thích bước.
    """

    def key(rect: pymupdf.Rect, page: int) -> tuple[int, int, float]:
        return page, int(rect.x0 >= width / 2 - 10), rect.y0

    pages = [(0, rows, regions)] + ([(1, *next_page)] if next_page else [])
    items: list[tuple[tuple[int, int, float], str | None]] = []
    for page, page_rows_, page_regions in pages:
        items += [(key(r, page), None) for r in page_regions]  # None: một hình, điểm dừng
        items += [(key(r, page), text) for r, text in page_rows_ if not r.intersects(region)]
    start = key(region, 0)
    lines = []
    for item_key, text in sorted(items, key=lambda item: item[0]):
        if item_key <= start:
            continue
        if text is None:
            break
        lines.append(text)
    return _keep_legend(_legend_entries(lines, rows=True))


def labels_in(words: list[tuple], region: pymupdf.Rect) -> bool:
    return any(LABEL.match(w[4]) and pymupdf.Rect(w[:4]).intersects(region) for w in words)


def match_callouts(
    words: list[tuple],
    legend: dict[str, str],
    region: pymupdf.Rect,
    *,
    page_legend: dict[str, str] | None = None,
) -> tuple[list[Callout], list[str]]:
    """Nhãn trong hình ↔ chú giải, làm bằng code nên là nội dung nguồn.

    `page_legend`: chú giải đi ngay sau một hình bitmap (`legend_after`), dùng khi số chú thích
    là pixel, không có trong lớp chữ. Khi đó gán cả chú giải đó cho hình, kèm cờ `PAGE_LEGEND`
    để biết chưa khớp từng số với vị trí.
    """
    labels = [
        word[4]
        for word in words
        if LABEL.match(word[4]) and pymupdf.Rect(word[:4]).intersects(region)
    ]
    if not labels and page_legend:
        ordered = sorted(page_legend, key=lambda v: (v.isdigit(), v.zfill(2)))
        return [Callout(label=k, text=page_legend[k]) for k in ordered], [PAGE_LEGEND]
    callouts, issues = [], []
    for label in sorted(set(labels), key=lambda v: (v.isdigit(), v.zfill(2))):
        if label in legend:
            callouts.append(Callout(label=label, text=legend[label]))
        else:
            issues.append(f"label_without_legend:{label}")
    issues += [f"duplicate_label:{label}" for label, n in Counter(labels).items() if n > 1]
    return callouts, issues
