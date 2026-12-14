from collections import Counter
from unittest.mock import Mock

import pytest

from src.core.privacy import mask_counted, mask_payload, mask_text
from src.domain.documents import DocumentWriteResult
from src.domain.ports import DocumentStore
from src.ingestion.chunkers.fixed import FixedSizeChunker
from src.ingestion.pipeline import IngestionPipeline

HOTLINE = "1900 23 23 89"  # Dạng tổng đài giả lập, không phải số thật trong tài liệu
MOBILE = "0912.345.678"


@pytest.mark.parametrize(
    "text",
    ["Gọi 1900 23 23 89 khi cần", "Gọi 1900232389.", "Tổng đài 1800 1234", "1900.23.23.89"],
)
def test_hotline_is_masked(text):
    masked = mask_text(text)
    assert "<HOTLINE>" in masked
    assert not any(char.isdigit() for char in masked)


@pytest.mark.parametrize(
    "text",
    [
        "Giá 1.800.000.000 VNĐ",
        "Giá 1900000000 đồng",
        "Phí 18000000 VND",
        "1900000000",
        "Năm 1900",
        "Mã 19001",
        "Quãng đường 1900 km",
        "Chiều rộng 1800-2000 mm",
        "Giai đoạn 1900-2000",
    ],
)
def test_prices_years_and_short_numbers_are_kept(text):
    assert mask_text(text) == text


def test_mask_counted_reports_counts_without_values():
    counts: Counter[str] = Counter()
    masked = mask_counted(f"{HOTLINE}, {MOBILE}, {HOTLINE}", counts)
    assert masked == "<HOTLINE>, <PHONE>, <HOTLINE>"
    assert counts == {"HOTLINE": 2, "PHONE": 1}
    assert mask_text(masked) == masked  # Chạy lại không đổi: trace mask lần hai vẫn an toàn


def test_pipeline_masks_before_chunking(tmp_path, make_document):
    path = tmp_path / "contact.md"
    path.write_text(
        f"# Cứu hộ {HOTLINE}\nKhi xe dừng giữa đường, gọi {HOTLINE} hoặc đại lý {MOBILE}.\n",
        encoding="utf-8",
    )
    store = Mock(spec=DocumentStore)
    store.write.side_effect = lambda document, chunks, **kwargs: DocumentWriteResult(
        document=document, chunks=chunks, status="stored"
    )
    # Cửa sổ nhỏ: số điện thoại chưa mask sẽ bị cắt đôi qua ranh giới chunk
    chunker = FixedSizeChunker(chunk_size=24, chunk_overlap=4)
    result = IngestionPipeline(store, chunker).ingest(path, make_document(path))

    stored = " ".join(chunk.text + " ".join(chunk.section_path) for chunk in result.chunks)
    for value in ("1900", "23 23 89", "345", "678"):
        assert value not in stored
    assert "Masked PII: HOTLINE=2, PHONE=1" in result.warnings
    assert not any(HOTLINE in warning or MOBILE in warning for warning in result.warnings)


def test_nested_trace_keeps_money_and_masks_contacts():
    payload = {
        "steps": [{"text": "Giá 1900000000 đồng", "hotline": "1900232389"}],
        "warnings": ["18000000", "Liên hệ: 18001234"],
        "total": 1900000000,
    }
    assert mask_payload(payload) == {
        "steps": [{"text": "Giá 1900000000 đồng", "hotline": "<HOTLINE>"}],
        "warnings": ["18000000", "Liên hệ: <HOTLINE>"],
        "total": 1900000000,
    }
