"""Trang xe vinfastvn.vn (sections.json của collector) → ReviewedBundle: phiên bản, giá niêm
yết, màu, khuyến mại, mô tả nội/ngoại thất và ảnh. Không ghi DB (docs/FACTS.md mục 1)."""

import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from src.domain.catalog import name_key_spaced
from src.domain.documents import Document
from src.domain.registry import family_of
from src.domain.structured import (
    Price,
    Promotion,
    ReviewedBundle,
    VehicleColor,
    VehicleImage,
    VehicleSection,
    VehicleVersion,
)
from src.ingestion.source_paths import page_slug

VINFASTVN_EXTRACTOR = (
    "vinfastvn-v4"  # v2 màu + ưu đãi; v3 đời xe + mô tả; v4 ảnh màu/nội/ngoại thất
)


def vinfastvn_bundle(doc: Document, page: dict, data_dir: Path | None = None) -> ReviewedBundle:
    """Phiên bản + giá niêm yết từ sections.json; bỏ giá ưu đãi (trang ghi chỉ tham khảo).

    `data_dir`: có thì nhập thêm ảnh đã tải về máy (kiểm tra file tồn tại); None thì bỏ qua ảnh.
    """
    notes = " ".join(page.get("price_notes", [])).casefold()
    vat = True if "đã bao gồm vat" in notes else False if "chưa bao gồm vat" in notes else None
    # Trang không ghi ngày hiệu lực: lấy ngày trang cập nhật, thiếu thì ngày thu thập.
    stamp = page.get("page_date_modified") or page["retrieved_at"]
    valid_from = datetime.fromisoformat(stamp).date()
    line_key, line_name = vinfastvn_line(doc)
    versions, prices = [], []
    for row in page.get("prices", []):
        name = " ".join(row["version"].split())
        digits = re.sub(r"\D", "", row.get("list_price") or "")
        key = re.sub(r"[^a-z0-9]+", "-", name_key_spaced(name)).strip("-")
        if not digits or not key or key in {v.version_key for v in versions}:
            continue
        locator, quote = f"{doc.source_uri}#prices", f"{name}: {row['list_price']}"
        versions.append(
            VehicleVersion(
                model=doc.model,
                version_key=key,
                version_name=name,
                line_key=line_key,
                line_name=line_name,
                source_locator=locator,
                source_quote=quote,
            )
        )
        prices.append(
            Price(
                version_key=key,
                list_price_vnd=int(digits),
                vat_included=vat,
                valid_from=valid_from,
                source_locator=locator,
                source_quote=quote,
            )
        )
    return ReviewedBundle(
        doc_id=doc.doc_id,
        checksum_sha256=doc.checksum_sha256,
        doc_family=family_of(doc.doc_id),
        reviewed_by="auto:" + VINFASTVN_EXTRACTOR,
        extractor_version=VINFASTVN_EXTRACTOR,
        vehicle_versions=versions,
        prices=prices,
        colors=vinfastvn_colors(doc, page, line_key),
        promotions=vinfastvn_promotions(doc, page, valid_from, line_key),
        vehicle_sections=vinfastvn_sections(doc, page, line_key),
        vehicle_images=vinfastvn_images(doc, page, line_key, data_dir) if data_dir else [],
    )


def vinfastvn_line(doc: Document) -> tuple[str, str]:
    """Mỗi trang xe là một đời: …/vinfast-vf-8-all-new/ → (vf-8-all-new, VF 8 All New).

    Tên đời lấy từ đường dẫn URL, không lấy tiêu đề trang (tiêu đề lẫn giá/quảng cáo).
    """
    line_key = page_slug(doc.source_uri).removeprefix("vinfast-")
    model_key = re.sub(r"[^a-z0-9]+", "-", name_key_spaced(doc.model)).strip("-")
    suffix = line_key.removeprefix(model_key + "-") if line_key.startswith(model_key + "-") else ""
    return line_key, " ".join([doc.model, *(w.capitalize() for w in suffix.split("-") if w)])


SECTIONS = {
    "tong_quan": "overview",
    "ngoai_that": "exterior",
    "noi_that": "interior",
    "an_toan": "safety",
    "van_hanh": "performance",
}


# Nội dung bán hàng của đại lý lẫn trong mô tả: hotline, ưu đãi (trùng/lệch khối ưu đãi chính),
# đặt cọc, trả góp, cam kết bảo hành. Không lưu để tool không trích nhầm. Mẫu hẹp: giữ "giảm xóc".
DEALER_NOISE = re.compile(
    r"\b0\d{2,3}[ .]?\d{3}[ .]?\d{3,4}\b"
    r"|liên hệ|đăng ký|báo giá|lái thử|tin nhắn|comment|giao xe"
    r"|bảng giá|đặt cọc|trả góp|chính sách bán hàng|bảo hành|ưu đãi"
    r"|giảm\s+(?:tới\s+|tối đa\s+|thêm\s+)?\d|miễn\s+(?:phí|100|lệ phí|thuế)"
    r"|chính hãng tại|^video\b",
    re.I,
)


IMAGE_SECTIONS = {
    "ngoai_that": "exterior",
    "noi_that": "interior",
}  # Không lấy ảnh thông số, tổng quan
IMAGE_ROOT = "raw/vinfastvn"  # local_path trong sections.json tương đối với thư mục này


def vinfastvn_images(
    doc: Document, page: dict, line_key: str, data_dir: Path
) -> list[VehicleImage]:
    """Ảnh màu (cùng source_locator với dòng colors) và ảnh ngoại/nội thất; chỉ ảnh có file."""
    by_url = {}
    for image in page.get("images", []):
        # File trang đã thu thập ghi "downloaded" hoặc "present" (ảnh đã có trên máy lúc thu thập)
        if image.get("status") in {"downloaded", "present"} and image.get("local_path"):
            for url in (image["source_uri"], *image.get("variants", [])):
                by_url.setdefault(url, image)

    def build(url, context, seq, locator, quote):
        image = by_url.get(url or "")
        if image is None:
            return None
        local_path = f"{IMAGE_ROOT}/{image['local_path']}"
        if not (data_dir / local_path).is_file():
            return None
        return VehicleImage(
            model=doc.model,
            line_key=line_key,
            context=context,
            seq=seq,
            local_path=local_path,
            checksum_sha256=image["checksum_sha256"],
            content_type=image["content_type"],
            source_locator=locator,
            source_quote=quote[:4000],
        )

    rows = [
        build(
            c.get("image_uri"),
            "color",
            c["index"],
            f"{doc.source_uri}#colors-{c['index']}",
            " · ".join(x for x in (c.get("group_label"), c.get("label")) if x) or "Ảnh màu xe",
        )
        for c in page.get("colors", [])
    ]
    for source_key, context in IMAGE_SECTIONS.items():
        urls = page.get("sections", {}).get(source_key, {}).get("images", [])
        rows += [
            build(url, context, seq, f"{doc.source_uri}#{source_key}-img-{seq}", url)
            for seq, url in enumerate(urls)
        ]
    return [row for row in rows if row is not None]


def vinfastvn_sections(doc: Document, page: dict, line_key: str) -> list[VehicleSection]:
    """Đoạn văn + bảng nguyên văn theo mục, bỏ nội dung bán hàng (DEALER_NOISE).

    Bỏ thong_so (thông số lấy từ HDSD) và ảnh.
    """
    rows = []
    for source_key, section in SECTIONS.items():
        content = page.get("sections", {}).get(source_key, {})
        texts = [" ".join(t.split()) for t in content.get("paragraphs", [])]
        tables = content.get("tables", [])
        texts += ["\n".join(" | ".join(cells) for cells in table) for table in tables]
        texts = [t for t in texts if t and not DEALER_NOISE.search(t)]
        for seq, text in enumerate(texts):
            rows.append(
                VehicleSection(
                    model=doc.model,
                    line_key=line_key,
                    section=section,
                    seq=seq,
                    text=text,
                    source_locator=f"{doc.source_uri}#{source_key}-{seq}",
                    source_quote=text,
                )
            )
    return rows


def vinfastvn_colors(doc: Document, page: dict, line_key: str) -> list[VehicleColor]:
    """Màu theo nút chọn màu. Trang không ghi tên màu: chỉ lưu hex/ảnh mẫu, không tự đặt tên."""
    colors = []
    for color in page.get("colors", []):
        label = color.get("group_label") or ""
        # "MÀU NÂNG CAO + 8.000.000 VNĐ" → 8000000; nhóm không ghi phụ phí thì để None
        surcharge = re.search(r"\+\s*([\d.]+)\s*VN", label)
        colors.append(
            VehicleColor(
                model=doc.model,
                line_key=line_key,
                color_group=color["group"],
                hex=color.get("hex"),
                swatch_uri=color.get("swatch_uri"),
                image_uri=color.get("image_uri"),
                surcharge_vnd=int(surcharge.group(1).replace(".", "")) if surcharge else None,
                source_locator=f"{doc.source_uri}#colors-{color['index']}",
                source_quote=" · ".join(x for x in (label, color.get("label")) if x),
            )
        )
    return colors


# Dòng trong khối ưu đãi nhưng không phải ưu đãi: tiêu đề, đặt cọc, bảo hành tiêu chuẩn, "liên hệ".
NOT_PROMOTION = re.compile(r":\s*$|^đặt cọc\b|^bảo hành\b|^ưu đãi riêng", re.I)
MILLION = re.compile(r"(\d+(?:[.,]\d+)?)\s*triệu", re.I)
PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")


def vinfastvn_promotions(doc: Document, page: dict, valid_from, line_key: str) -> list[Promotion]:
    """Ưu đãi chữ tự do của trang đại lý. Trang không ghi hạn chương trình nên valid_to=None.

    "tới hết 2/2029" trong dòng sạc pin là thời hạn quyền lợi, không phải hạn chương trình.
    """
    promotions = []
    for seq, text in enumerate(page.get("promotions", [])):
        title = " ".join(text.split())
        if NOT_PROMOTION.search(title):
            continue
        lower = title.casefold()
        percent = PERCENT.search(title)
        million = MILLION.search(title)
        values = {}
        if lower.startswith("miễn") and "thuế" in lower:
            values = {"benefit_type": "fee_waiver"}
            if percent:
                values["percent"] = Decimal(percent.group(1).replace(",", "."))
        elif "giảm" in lower and percent:
            values = {
                "benefit_type": "discount_percent",
                "percent": Decimal(percent.group(1).replace(",", ".")),
            }
        elif "giảm" in lower and million:
            amount = Decimal(million.group(1).replace(",", "."))
            values = {"benefit_type": "discount_vnd", "amount_vnd": int(amount * 1_000_000)}
        elif "miễn phí" in lower:
            values = {"benefit_type": "free_service"}
        elif lower.startswith("tặng"):
            values = {"benefit_type": "gift"}
        else:
            values = {"benefit_type": "other"}
        eligibility = re.search(r"đối với\s+(.+)$", title, re.I)
        promotions.append(
            Promotion(
                model=doc.model,
                line_key=line_key,
                title=title,
                up_to="giảm tới" in lower,
                eligibility=eligibility.group(1).strip() if eligibility else "",
                valid_from=valid_from,
                source_locator=f"{doc.source_uri}#promotions-{seq}",
                source_quote=title,
                **values,
            )
        )
    return promotions
