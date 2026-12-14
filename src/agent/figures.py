"""Hình minh họa trong câu trả lời: liệt kê hình của kết quả tìm cho LLM, gửi ảnh, kiểm tra
hình và số chú thích LLM chọn."""

from __future__ import annotations

import base64
import logging
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from src.domain.documents import Chunk, RetrievedChunk
from src.domain.figures import ICON_TOKEN, STEP_CAPTION, Figure, inline_icon_path

logger = logging.getLogger(__name__)

MAX_IMAGES_PER_TURN = 4  # Hình cùng trang/mục chỉ thêm khi số ảnh mới của lượt còn dưới mức này


class FigureRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    figure: str = Field(description="Mã hình trong danh sách hình của search_docs, vd. p016-01")
    callout: str | None = Field(
        default=None, description="Số chú thích trên hình, vd. 1; bỏ trống khi chọn cả hình"
    )


class FigureCitation(BaseModel):
    """Hình được trích (theo số chú thích hoặc cả hình), đã kiểm tra có trong danh sách đưa LLM."""

    model_config = ConfigDict(frozen=True)

    label: str  # Mã hiển thị, vd. p016-01
    figure_id: str
    doc_id: str
    pdf_page: int | None  # Hình PDF
    section_id: str | None  # Hình sách HTML
    image_path: str  # Tương đối với DATA_DIR/processed
    callout: str | None  # None: cả hình
    callout_text: str | None  # Chú giải đọc bằng code, nội dung nguồn


class FigureCatalog:
    """Hình theo chunk chú thích của nó (`Figure.chunk_id`) và theo trang/mục của chunk tìm
    được; nhớ mã đã đưa cho LLM và hình đã gửi ảnh để kiểm tra lựa chọn."""

    def __init__(self, figures: Sequence[Figure]) -> None:
        self._by_chunk: dict[str, Figure] = {f.chunk_id: f for f in figures if f.chunk_id}
        # (doc_id, trang PDF hoặc section_id HTML) → hình theo thứ tự
        self._by_place: dict[tuple[str, int | str], list[Figure]] = {}
        for f in figures:
            place = f.pdf_page if f.pdf_page is not None else f.section_id
            self._by_place.setdefault((f.doc_id, place), []).append(f)
        self._offered: dict[str, Figure] = {}
        self._pending: list[str] = []  # Mã hình đã liệt kê, chưa gửi ảnh
        self._seen: set[str] = set()  # Mã hình LLM đã nhận ảnh

    def _label(self, figure: Figure) -> str:
        # "<doc_id>#fig-016-01" → "p016-01"; "<doc_id>#om-1272217-01" → "om-1272217-01";
        # trùng mã giữa hai tài liệu thì thêm doc_id
        name = figure.figure_id.rsplit("#", 1)[-1]
        label = "p" + name.removeprefix("fig-") if name.startswith("fig-") else name
        taken = self._offered.get(label)
        return (
            label
            if taken is None or taken.figure_id == figure.figure_id
            else f"{label}@{figure.doc_id}"
        )

    def _near(self, chunk: Chunk) -> list[Figure]:
        places: list[int | str] = []
        if chunk.page_start is not None:
            places += range(chunk.page_start, (chunk.page_end or chunk.page_start) + 1)
        if chunk.section_id:
            places.append(chunk.section_id)
        return [f for place in places for f in self._by_place.get((chunk.doc_id, place), [])]

    def _list(self, figure: Figure, where: str) -> str:
        label = self._label(figure)
        if label not in self._offered:
            self._pending.append(label)
        self._offered[label] = figure
        if STEP_CAPTION in figure.callout_issues:
            step = figure.callouts[0]
            legend = f"hình minh họa bước {step.label}: {step.text}; không có số trên hình"
        elif figure.callouts:
            legend = "; ".join(f"số {x.label} = {x.text}" for x in figure.callouts)
        else:
            legend = "không có chú giải"
        return f"- {label} ({where}): {legend}"

    def offer(self, numbered: list[tuple[int, RetrievedChunk]]) -> str:
        """Dòng mô tả hình nối sau <tool_result>: hình của các chunk chú thích trong kết quả, rồi
        hình cùng trang/mục với kết quả khi số ảnh mới của lượt chưa tới `MAX_IMAGES_PER_TURN`."""
        lines = [
            self._list(figure, f"hình của [{n}]")
            for n, hit in numbered
            if (figure := self._by_chunk.get(hit.chunk.chunk_id)) is not None
        ]
        listed = {f.figure_id for f in self._offered.values()}
        for n, hit in numbered:
            for figure in self._near(hit.chunk):
                if len(self._pending) >= MAX_IMAGES_PER_TURN:
                    break
                if figure.figure_id not in listed:
                    listed.add(figure.figure_id)
                    place = "trang" if figure.pdf_page is not None else "mục"
                    lines.append(self._list(figure, f"cùng {place} với [{n}]"))
        if not lines:
            return ""
        return (
            '\n<figures trust="data">\nHình của các kết quả trên (chú giải do code đọc từ sách):\n'
            + "\n".join(lines).replace("</figures>", "&lt;/figures&gt;")
            + "\n</figures>"
        )

    def offered(self) -> dict[str, str]:
        return {label: f.figure_id for label, f in self._offered.items()}

    def take_images(
        self, read_image: Callable[[str], tuple[bytes, str] | None], intro: str
    ) -> tuple[list[str], dict[str, Any]] | None:
        """(mã hình, message user chứa ảnh) của các hình mới liệt kê có ảnh; không có thì None."""
        labels, self._pending = self._pending, []
        content: list[dict[str, Any]] = [{"type": "text", "text": intro}]
        sent = []
        for label in labels:
            found = read_image(self._offered[label].image_path)
            if found is None:
                continue
            data, media_type = found
            content.append({"type": "text", "text": f"Hình {label}:"})
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{media_type};base64," + base64.b64encode(data).decode()
                    },
                }
            )
            sent.append(label)
        self._seen.update(sent)
        if not sent:
            return None
        return sent, {"role": "user", "content": content}

    def resolve(self, refs: Sequence[FigureRef]) -> list[FigureCitation]:
        """Giữ lựa chọn có mã hình đã đưa và số có trong chú giải của hình đó; chọn cả hình
        (không số, hoặc hình không có chú giải) chỉ khi LLM đã nhận ảnh của hình."""
        out: list[FigureCitation] = []
        chosen: set[tuple[str, str | None]] = set()
        for ref in refs:
            figure = self._offered.get(ref.figure)
            # Hình không có chú giải (danh sách số chưa ghép được lúc ingest): chọn theo số thành
            # chọn cả hình, vẫn cần LLM đã thấy ảnh
            if not ref.callout or (figure is not None and not figure.callouts):
                callout = None
                valid = figure is not None and ref.figure in self._seen
            else:
                callout = (
                    next((c for c in figure.callouts if c.label == ref.callout), None)
                    if figure
                    else None
                )
                valid = callout is not None
            key = (ref.figure, callout.label if callout else None)
            if not valid or key in chosen:
                logger.warning("bỏ tham chiếu hình không hợp lệ: %s số %s", ref.figure, ref.callout)
                continue
            chosen.add(key)
            out.append(
                FigureCitation(
                    label=ref.figure,
                    figure_id=figure.figure_id,
                    doc_id=figure.doc_id,
                    pdf_page=figure.pdf_page,
                    section_id=figure.section_id,
                    image_path=figure.image_path,
                    callout=callout.label if callout else None,
                    callout_text=callout.text if callout else None,
                )
            )
        return out


class IconCitation(BaseModel):
    """Icon xen trong chữ nguồn (`[biểu tượng:<id>]`) có trong câu trả lời hoặc trích dẫn."""

    model_config = ConfigDict(frozen=True)

    icon_id: str
    doc_id: str
    image_path: str  # Tương đối với DATA_DIR/processed


def cite_icons(
    answer: str, quotes: Sequence[str], hits: Sequence[RetrievedChunk]
) -> tuple[str, list[IconCitation]]:
    """Giữ mã icon trong `answer` khi có trong chunk của lượt này, bỏ mã còn lại; trả kèm icon của
    `answer` và các trích dẫn để giao diện hiện ảnh tại đúng chỗ."""
    seen = {
        icon_id: hit.chunk.doc_id
        for hit in hits
        for icon_id in ICON_TOKEN.findall(hit.chunk.text)
        if icon_id
    }
    answer = ICON_TOKEN.sub(lambda m: m[0] if m[1] in seen else "", answer)
    used = dict.fromkeys(i for text in (answer, *quotes) for i in ICON_TOKEN.findall(text) if i)
    return answer, [
        IconCitation(icon_id=i, doc_id=seen[i], image_path=inline_icon_path(seen[i], i))
        for i in used
        if i in seen
    ]
