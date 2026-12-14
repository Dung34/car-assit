"""PDF brochure → text.md, layout.json, specs.json/csv, run.json và ảnh vùng từng trang.

Đọc tuần tự. Mỗi trang một call VLM (kèm ảnh trang trước và lớp chữ PDF) → vùng, block, bảng.
Vùng bảng nhỏ hơn trang được đọc lần hai từ ảnh cắt phóng to (một call mỗi vùng): bảng phóng to
là bảng chính, lần đọc đầu để so. Mọi call lưu checkpoint nên chạy lại không tốn call. Kiểm tra
số theo vị trí, cấu trúc, độ phủ và vùng là code, không gọi thêm model.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import time
from collections import Counter
from pathlib import Path
from typing import Literal

from src.core.files import atomic_write
from src.ingestion.brochure.layout import analyze, page_markdown
from src.ingestion.brochure.pages import (
    RENDER_MAX_SIDE,
    BrochurePdf,
    PageInfo,
    inspect_pdf,
    render_page,
    render_zones,
)
from src.ingestion.brochure.verify import (
    NUMBER,
    TableLocator,
    aligned_values,
    same_value,
    tokens,
    zone_text,
)
from src.ingestion.brochure.vlm import (
    GeminiPageReader,
    PageReading,
    SpecTable,
    TableBody,
    Usage,
    VLMError,
    Zone,
)

logger = logging.getLogger(__name__)
PREVIOUS_MAX_SIDE = 1024  # Ảnh trang trước chỉ để hiểu ngữ cảnh, không cần nét
ZOOM_MIN_GAIN = 1.3  # Chỉ đọc lại vùng bảng khi ảnh cắt nét hơn ảnh trang ít nhất 1,3 lần
ZOOM_PAD = 40  # Nới box vùng (thang 0–1000): box VLM hay khoanh chặt, cắt mất chữ ở mép
LIGHT_TEXT_CHARS = 6000  # Lớp chữ dài hơn: đọc nhẹ ngay (bảng đọc riêng theo vùng)
VOTE_PAD = 100  # Lần đọc thứ ba: khung cắt rộng hơn hẳn để là mẫu độc lập (không cùng mép cắt)
VOTE_MAX_SIDE = 2048
# Tiêu đề cột nhãn hàng (so theo từ, bỏ dấu); tên cột khác coi là phiên bản xe
LABEL_HEADERS = {
    " ".join(sorted(tokens(header)))
    for header in (
        "Phiên bản",
        "Thông số",
        "Thông số kỹ thuật",
        "Hạng mục",
        "Mục",
        "Trang bị",
        "Tính năng",
        "Version",
        "Specifications",
        "Specification",
        "Items",
        "Features",
    )
}


def check_value(
    raw: str, page: PageInfo
) -> Literal["verified", "not_in_text_layer", "image_unverified", "no_number"]:
    """Kiểm tra block highlight: mọi số có trong lớp chữ trang (không có hàng/cột để định vị)."""
    numbers = NUMBER.findall(raw)
    if not numbers:
        return "no_number"
    if not page.has_text_layer:
        return "image_unverified"
    available = set(NUMBER.findall(page.text))
    return "verified" if all(number in available for number in numbers) else "not_in_text_layer"


def _cache_key(brochure: BrochurePdf, page: int, reader: GeminiPageReader) -> dict:
    return {
        "sha256": brochure.sha256,
        "page": page,
        "model": reader.model,
        "prompt": reader.prompt_version,
        "thinking": reader.thinking,
        "max_side": RENDER_MAX_SIDE,
        "previous_max_side": PREVIOUS_MAX_SIDE,
    }


def _load_checkpoint(path: Path, key: dict) -> dict | None:
    if not path.is_file():
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("key") != key:
        return None
    return {
        "reading": PageReading.model_validate(record["reading"]),
        "usage": Usage(**record["usage"]),
        "seconds": record.get("seconds"),
        "light": record.get("light", False),
        "cached": True,
    }


def _read_page(
    brochure: BrochurePdf, page: PageInfo, reader: GeminiPageReader, path: Path, key: dict
) -> dict:
    name, number = brochure.path.name, page.number
    png = render_page(brochure.path, number)
    previous = (
        render_page(brochure.path, number - 1, max_side=PREVIOUS_MAX_SIDE) if number > 1 else None
    )
    text_layer = page.text if page.has_text_layer else ""
    light = len(text_layer) > LIGHT_TEXT_CHARS
    while True:
        logger.info(
            "%s trang %d: gửi %s%s, ảnh %d KB%s%s",
            name,
            number,
            reader.model,
            " (đọc nhẹ)" if light else "",
            len(png) // 1024,
            f" + trang trước {len(previous) // 1024} KB" if previous else "",
            f" + lớp chữ {len(text_layer)} ký tự" if text_layer else "",
        )
        started = time.monotonic()
        try:
            reading, usage = reader.read_page(
                png, previous_png=previous, text_layer=text_layer, light=light
            )
            break
        except VLMError as exc:
            logger.warning("%s trang %d: lỗi sau %.1fs: %s", name, number, _since(started), exc)
            if light:
                return {"error": str(exc)}
            light = True  # Thử lại một lần: bỏ chép hàng bảng để output ngắn
    seconds = _since(started)
    logger.info(
        "%s trang %d: xong %.1fs, token vào/ra %d/%d, %d vùng, %d block, %d bảng",
        name,
        number,
        seconds,
        usage.input_tokens,
        usage.output_tokens,
        len(reading.zones),
        len(reading.blocks),
        len(reading.tables),
    )
    record = {"key": key, "reading": reading.model_dump(), "usage": usage.__dict__}
    record |= {"seconds": seconds, "light": light}
    atomic_write(path, json.dumps(record, ensure_ascii=False, indent=1))
    return {
        "reading": reading,
        "usage": usage,
        "seconds": seconds,
        "light": light,
        "cached": False,
    }


def _since(started: float) -> float:
    return round(time.monotonic() - started, 1)


def _zoom_box(zone: Zone, page: PageInfo, *, required: bool) -> list[int] | None:
    """Box đã nới của vùng bảng nếu cắt ra nét hơn đáng kể (hoặc `required`: trang đọc nhẹ, bảng
    chỉ được đọc qua vùng); None khi box sai hoặc vùng gần cả trang mà không bắt buộc."""
    if len(zone.box_2d) != 4:
        return None
    y0, x0, y1, x1 = zone.box_2d
    if not (0 <= y0 < y1 <= 1000 and 0 <= x0 < x1 <= 1000):
        return None
    width = (x1 - x0) / 1000 * page.width_pt
    height = (y1 - y0) / 1000 * page.height_pt
    if not required and max(page.width_pt, page.height_pt) / max(width, height) < ZOOM_MIN_GAIN:
        return None
    return _pad(zone.box_2d, ZOOM_PAD)


def _pad(box: list[int], pad: int) -> list[int]:
    y0, x0, y1, x1 = box
    return [max(0, y0 - pad), max(0, x0 - pad), min(1000, y1 + pad), min(1000, x1 + pad)]


def _read_zone(
    brochure: BrochurePdf,
    page: PageInfo,
    zone_id: str,
    box: list[int],
    reader: GeminiPageReader,
    path: Path,
    key: dict,
    max_side: int,
) -> tuple[list[TableBody] | None, Usage | None, bool]:
    """Bảng đọc từ ảnh cắt vùng (checkpoint nếu có): (bảng hoặc None khi lỗi, usage, call mới?)."""
    record = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if record.get("key") == key:
        usage = Usage(**record.get("usage", {"input_tokens": 0, "output_tokens": 0}))
        return [TableBody.model_validate(t) for t in record["tables"]], usage, False
    text_layer = zone_text(page.words, box) if page.has_text_layer else ""
    png = render_page(brochure.path, page.number, box=box, max_side=max_side)
    name = brochure.path.name
    logger.info(
        "%s trang %d vùng %s: đọc bảng từ ảnh cắt %d px, %d KB%s",
        name,
        page.number,
        zone_id,
        max_side,
        len(png) // 1024,
        f" + lớp chữ {len(text_layer)} ký tự" if text_layer else "",
    )
    started = time.monotonic()
    try:
        result, usage = reader.read_tables(png, text_layer=text_layer)
    except VLMError as exc:
        logger.warning("%s trang %d vùng %s: lỗi: %s", name, page.number, zone_id, exc)
        return None, None, True
    logger.info(
        "%s trang %d vùng %s: xong %.1fs, token vào/ra %d/%d, %d bảng, %d hàng",
        name,
        page.number,
        zone_id,
        _since(started),
        usage.input_tokens,
        usage.output_tokens,
        len(result.tables),
        sum(len(t.rows) for t in result.tables),
    )
    tables = [table.model_dump() for table in result.tables]
    record = {"key": key, "tables": tables, "usage": usage.__dict__}
    atomic_write(path, json.dumps(record, ensure_ascii=False, indent=1))
    return list(result.tables), usage, True


def _zoom_tables(
    brochure: BrochurePdf,
    page: PageInfo,
    reading: PageReading,
    reader: GeminiPageReader,
    cache: Path,
    page_key: dict,
    light: bool,
) -> tuple[dict[str, tuple[list[int], list[TableBody]]], list[Usage], int, list[str]]:
    """Vùng → (box, bảng đọc từ ảnh cắt phóng to); kèm usage mọi lần đọc, số call mới, cờ lỗi."""
    referenced = {table.zone_id for table in reading.tables}
    zoomed, usages, flags, new_calls = {}, [], [], 0
    for zone in reading.zones:
        if zone.kind != "spec_table" and zone.id not in referenced:
            continue
        box = _zoom_box(zone, page, required=light and zone.kind == "spec_table")
        if box is None:
            continue
        key = page_key | {"zone": zone.id, "box": box, "table_prompt": reader.table_prompt_version}
        path = cache / f"{page.number:03d}.{zone.id}.json"
        tables, usage, called = _read_zone(
            brochure, page, zone.id, box, reader, path, key, RENDER_MAX_SIDE
        )
        new_calls += called
        if tables is None:
            flags.append(f"zoom_failed:{zone.id}")
            if zone.id not in referenced:  # Lần đọc trang không có bảng này để dùng thay
                flags.append(f"table_missing:{zone.id}")
            continue
        zoomed[zone.id] = (box, tables)
        usages.append(usage)
    return zoomed, usages, new_calls, flags


def _is_label_header(column: str) -> bool:
    """Tiêu đề cột nhãn hàng ("Phiên bản", "Thông số / Specifications"), không phải phiên bản."""
    parts = [" ".join(sorted(tokens(part))) for part in re.split(r"[/|]", column)]
    return any(parts) and all(part in LABEL_HEADERS for part in parts if part)


def _drop_label_header(table: TableBody) -> TableBody:
    """Bỏ tiêu đề cột nhãn bị VLM tính là cột giá trị.

    VF 7 trang 13: columns ["Phiên bản", "Eco", "Plus", "Plus AWD"] nhưng mọi hàng có 3 giá trị
    → giá trị lệch sang trái một cột. Chỉ sửa khi MỌI hàng thiếu đúng một giá trị VÀ cột đầu là
    tiêu đề cột nhãn; `ECO | PLUS` chỉ có một giá trị là thiếu ô (cờ column_count), không phải lệch.
    """
    columns = table.columns
    if (
        len(columns) > 1
        and _is_label_header(columns[0])
        and table.rows
        and all(len(r.values) == len(columns) - 1 for r in table.rows)
    ):
        return table.model_copy(update={"columns": columns[1:]})
    return table


def _numeric_conflict(table: TableBody, other: list[TableBody]) -> bool:
    """Có ô chứa số mà hai lần đọc khác nhau (cần lần đọc thứ ba trên trang ảnh)."""
    for row, alt in zip(table.rows, aligned_values(table, other), strict=True):
        for raw, value in zip(row.values, alt, strict=False):
            if value is not None and not same_value(raw, value) and NUMBER.findall(raw + value):
                return True
    return False


def _settle(
    raw: str, others: list[str | None], label: str, values: list[str], column: int, locator
) -> tuple[str, str, list[str]]:
    """Chốt giá trị một ô từ lần đọc chính và các lần đọc khác → (giá trị, reads, alternatives)."""
    seen = [value for value in others if value is not None]
    if not seen:
        return raw, "single", []
    if all(same_value(value, raw) for value in seen):
        return raw, "agree", []
    distinct = []
    for value in [raw, *seen]:
        if not any(same_value(value, kept) for kept in distinct):
            distinct.append(value)
    if locator and any(NUMBER.findall(value) for value in distinct):
        fitting = [
            value
            for value in distinct
            if locator.check(label, [*values[:column], value, *values[column + 1 :]], column)
            == "position_ok"
        ]
        if len(fitting) == 1:
            return fitting[0], "text_layer", [v for v in distinct if v is not fitting[0]]
    if len(seen) >= 2:  # Lần đọc chính + ít nhất hai lần khác: bỏ phiếu
        votes = {value: sum(same_value(value, x) for x in [raw, *seen]) for value in distinct}
        chosen = max(distinct, key=lambda value: votes[value])
        if votes[chosen] >= 2:
            return chosen, "voted", [v for v in distinct if v is not chosen]
        return raw, "conflict", distinct[1:]
    return raw, "differ", distinct[1:]


def _table_entry(
    page: PageInfo,
    table: SpecTable,
    box: list[int] | None,
    others: list[list[TableBody]],
    source: str,
) -> dict:
    """`others`: các lần đọc khác của cùng vùng (lần đọc trang, lần đọc thứ ba nếu có)."""
    locator = TableLocator(page.words, box, table.columns) if page.has_text_layer else None
    aligned = [aligned_values(table, other) for other in others if other]
    rows = []
    for index, row in enumerate(table.rows):
        flags = [] if len(row.values) == len(table.columns) else ["column_count"]
        cells = []
        for column, (name, raw) in enumerate(zip(table.columns, row.values, strict=False)):
            other_values = [read[index][column] for read in aligned if column < len(read[index])]
            raw, reads, alternatives = _settle(
                raw, other_values, row.label, row.values, column, locator
            )
            values = [*row.values[:column], raw, *row.values[column + 1 :]]
            if locator:
                check = locator.check(row.label, values, column)
            else:
                check = "image_unverified" if NUMBER.findall(raw) else "no_number"
            cell = {"column": name, "raw": raw, "check": check, "reads": reads}
            cells.append(cell | ({"alternatives": alternatives} if alternatives else {}))
        rows.append(
            {
                "section": row.section,
                "label": row.label,
                "footnote": row.footnote,
                "flags": flags,
                "cells": cells,
            }
        )
    return {
        "page": page.number,
        "zone_id": table.zone_id,
        "source": source,
        "has_text_layer": page.has_text_layer,
        "title": table.title,
        "columns": table.columns,
        "rows": rows,
    }


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").split())


def _markdown_table(table: dict) -> str:
    columns = [column or "Giá trị" for column in table["columns"]]
    lines = [
        f"\n### {table['title']}\n" if table["title"] else "",
        "| Mục | Thông số | " + " | ".join(map(_cell, columns)) + " |",
        "|---|---|" + "---|" * len(columns),
    ]
    for row in table["rows"]:
        values = [_cell(cell["raw"]) for cell in row["cells"]]
        label = _cell(row["label"] + (f" ({row['footnote']})" if row["footnote"] else ""))
        lines.append(f"| {_cell(row['section'])} | {label} | " + " | ".join(values) + " |")
    return "\n".join(line for line in lines if line)


def ingest_brochure(pdf: Path, out_dir: Path, reader: GeminiPageReader) -> dict:
    """Đọc toàn bộ brochure tuần tự, ghi kết quả vào `out_dir`, trả nội dung run.json."""
    brochure = inspect_pdf(pdf)
    cache = out_dir / "pages"
    cache.mkdir(parents=True, exist_ok=True)
    logger.info(
        "%s: %d trang (%d có lớp chữ), model %s, prompt %s, thinking %s",
        pdf.name,
        len(brochure.pages),
        sum(page.has_text_layer for page in brochure.pages),
        reader.model,
        reader.prompt_version,
        reader.thinking,
    )
    source = {"file": pdf.name, "sha256": brochure.sha256, "pages": len(brochure.pages)}
    tables, layouts, pages, text = [], [], [], [f"# {pdf.name}"]
    for page in brochure.pages:
        key = _cache_key(brochure, page.number, reader)
        path = cache / f"{page.number:03d}.json"
        result = _load_checkpoint(path, key)
        if result:
            logger.info("%s trang %d: dùng checkpoint", pdf.name, page.number)
        else:
            result = _read_page(brochure, page, reader, path, key)
        status = {
            "page": page.number,
            "has_text_layer": page.has_text_layer,
            "text_quality": round(page.text_quality, 3),
        }
        if "error" in result:
            pages.append(status | {"status": "error", "error": result["error"]})
            text.append(f"\n<!-- trang {page.number}: không đọc được: {result['error']} -->\n")
            continue

        reading: PageReading = result["reading"]
        zoomed, zoom_usages, zoom_calls, zoom_flags = _zoom_tables(
            brochure, page, reading, reader, cache, key, result["light"]
        )
        if result["light"]:
            zoom_flags.append("light_read")
        boxes = {zone.id: zone.box_2d for zone in reading.zones}
        final: list[tuple[SpecTable, list[int] | None, list[list[TableBody]], str]] = []
        for zone_id, (box, zone_tables) in zoomed.items():
            first = [
                _drop_label_header(table) for table in reading.tables if table.zone_id == zone_id
            ]
            zone_tables = [_drop_label_header(table) for table in zone_tables]
            if not zone_tables:
                zoom_flags.append(f"zoom_empty:{zone_id}")
                continue
            vote: list[TableBody] = []
            if not page.has_text_layer and any(_numeric_conflict(t, first) for t in zone_tables):
                # Trang ảnh, hai lần đọc lệch số: đọc lần ba ở cỡ ảnh khác rồi bỏ phiếu
                vote_box = _pad(boxes[zone_id], VOTE_PAD)
                vote_key = key | {"zone": zone_id, "box": vote_box, "vote_max_side": VOTE_MAX_SIDE}
                vote_key |= {"table_prompt": reader.table_prompt_version}
                path = cache / f"{page.number:03d}.{zone_id}.vote.json"
                voted, usage, called = _read_zone(
                    brochure, page, zone_id, vote_box, reader, path, vote_key, VOTE_MAX_SIDE
                )
                zoom_calls += called
                if voted is None:
                    zoom_flags.append(f"vote_failed:{zone_id}")
                else:
                    vote = voted
                    zoom_usages.append(usage)
            for table in zone_tables:
                spec = SpecTable(zone_id=zone_id, **table.model_dump())
                final.append((spec, box, [list(first), vote], "zoom"))
        replaced = {zone_id for zone_id, (_, zone_tables) in zoomed.items() if zone_tables}
        for table in reading.tables:
            if table.zone_id not in replaced:
                box = boxes.get(table.zone_id)
                table = _drop_label_header(table)
                final.append((table, box if box and len(box) == 4 else None, [], "page"))
        order = {zone_id: index for index, zone_id in enumerate(boxes)}
        final.sort(key=lambda item: order.get(item[0].zone_id, len(order)))

        layer = (page.text, page.words) if page.has_text_layer else ("", [])
        final_reading = reading.model_copy(update={"tables": [item[0] for item in final]})
        layout = analyze(final_reading, *layer)
        flags = layout.flags + zoom_flags
        # Trang có tiêu đề trang (heading cấp 1) không thể là phần tiếp của trang trước.
        own_title = any(block.type == "heading" and block.level == 1 for block in reading.blocks)
        continues = reading.continues_previous and page.number > 1 and not own_title
        lines, has_heading = page_markdown(layout)
        page_tables = [_table_entry(page, *item) for item in final]
        tables.extend(page_tables)
        suffix = ": tiếp nội dung trang trước" if continues else ""
        text.append(f"\n<!-- trang {page.number}{suffix} -->\n")
        if not continues and not has_heading and (lines or page_tables):
            text.append(f"\n## Trang {page.number}\n")  # Không để nội dung dính vào mục trước
        text.extend(lines)
        text.extend(_markdown_table(table) for table in page_tables)

        render_zones(
            pdf,
            page.number,
            [(f"{zone.id} {zone.kind}", zone.box_2d) for zone in reading.zones],
            cache / f"{page.number:03d}.zones.jpg",
        )
        layouts.append(
            {
                "page": page.number,
                "has_text_layer": page.has_text_layer,
                "continues_previous": continues,
                "layout_notes": reading.layout_notes,
                "coverage": layout.coverage,
                "outside_ratio": layout.outside_ratio,
                "flags": flags,
                "zoomed_zones": list(zoomed),
                "zones": [zone.model_dump() for zone in reading.zones],
                "blocks": [
                    block.model_dump()
                    | (
                        {"check": check_value(block.text, page)}
                        if block.type == "highlight"
                        else {}
                    )
                    for block in reading.blocks
                ],
            }
        )
        usage: Usage = result["usage"]
        new_calls = (0 if result["cached"] else 1) + zoom_calls
        pages.append(
            status
            | {"status": "cached" if result["cached"] else "read", "seconds": result["seconds"]}
            | {"new_calls": new_calls, "zoomed_zones": len(zoomed)}
            | {
                "input_tokens": usage.input_tokens + sum(u.input_tokens for u in zoom_usages),
                "output_tokens": usage.output_tokens + sum(u.output_tokens for u in zoom_usages),
            }
            | {"coverage": layout.coverage, "outside_ratio": layout.outside_ratio}
            | {"flags": flags}
        )

    extractor = {
        "model": reader.model,
        "prompt": reader.prompt_version,
        "table_prompt": reader.table_prompt_version,
        "thinking": reader.thinking,
    }
    atomic_write(
        out_dir / "specs.json",
        json.dumps(
            {"source": source, "extractor": extractor, "tables": tables},
            ensure_ascii=False,
            indent=1,
        ),
    )
    atomic_write(
        out_dir / "layout.json",
        json.dumps(
            {"source": source, "extractor": extractor, "pages": layouts},
            ensure_ascii=False,
            indent=1,
        ),
    )
    atomic_write(out_dir / "specs.csv", _csv(tables))
    markdown = re.sub(r"\n{3,}", "\n\n", "\n".join(text)).strip()
    atomic_write(out_dir / "text.md", markdown + "\n")

    cells = [cell for table in tables for row in table["rows"] for cell in row["cells"]]
    checks = Counter(cell["check"] for cell in cells)
    reads = Counter(cell["reads"] for cell in cells)
    flags = Counter(flag.split(":")[0] for page in pages for flag in page.get("flags", []))
    run = {
        "source": source,
        "extractor": extractor,
        "totals": {
            "failed_pages": sum(page["status"] == "error" for page in pages),
            # Vùng bảng đọc lỗi, không có bảng dự phòng: chạy lại để đọc tiếp (như trang lỗi)
            "missing_tables": flags["table_missing"],
            "flagged_pages": sum(bool(page.get("flags")) for page in pages),
            "flags": dict(flags),
            "tables": len(tables),
            "rows": sum(len(table["rows"]) for table in tables),
            "column_count_flags": sum(
                "column_count" in row["flags"] for table in tables for row in table["rows"]
            ),
            "checks": dict(checks),
            "reads": dict(reads),
            "new_calls": sum(page.get("new_calls", 0) for page in pages),
            "input_tokens": sum(page.get("input_tokens", 0) for page in pages),
            "output_tokens": sum(page.get("output_tokens", 0) for page in pages),
        },
        "pages": pages,
    }
    atomic_write(out_dir / "run.json", json.dumps(run, ensure_ascii=False, indent=1))
    return run


def _csv(tables: list[dict]) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "page",
            "zone",
            "source",
            "table",
            "section",
            "label",
            "column",
            "value",
            "footnote",
            "check",
            "reads",
            "flags",
        ]
    )
    for table in tables:
        for row in table["rows"]:
            for cell in row["cells"]:
                writer.writerow(
                    [
                        table["page"],
                        table["zone_id"],
                        table["source"],
                        table["title"],
                        row["section"],
                        row["label"],
                        cell["column"],
                        cell["raw"],
                        row["footnote"],
                        cell["check"],
                        cell["reads"],
                        ";".join(row["flags"]),
                    ]
                )
    return output.getvalue()
