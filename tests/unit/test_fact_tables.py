"""Bundle dữ kiện đã duyệt: kiểm mẫu xe, phiên bản trước khi thành fact_batch."""

from types import SimpleNamespace

import pytest

from src.domain.structured import ReviewedBundle
from src.review.facts import bundle_blockers, import_reviewed

CATALOG = [
    {"model": "LUX A2.0", "group": "SEDAN", "aliases": ["Lux A"]},
    {"model": "VF MPV 7", "group": "MPV", "aliases": ["MPV 7"]},
    {"model": "VF 3", "group": "MINICAR", "aliases": []},
]
PRICE_PAGE = "https://vinfastauto.com/vn_vi/bang-gia-xe"
QUOTE = {"source_locator": f"{PRICE_PAGE}#p1", "source_quote": "VF 3: 299.000.000 VNĐ"}
VERSION = {"model": "VF 3", "version_key": "vf3-base", "version_name": "VF 3"} | QUOTE
PRICE = {"version_key": "vf3-base", "list_price_vnd": 299_000_000, "valid_from": "2026-12-01"}


def test_script_bundles_pass_the_same_model_and_version_checks():
    base = {
        "doc_id": "vinfastvn-vf3",
        "checksum_sha256": "0" * 64,
        "doc_family": "vinfastvn-vf3",
        "reviewed_by": "t",
        "extractor_version": "v1",
    }
    good = ReviewedBundle(**base, vehicle_versions=[VERSION], prices=[PRICE | QUOTE])
    assert bundle_blockers(good, CATALOG) == []
    bad = ReviewedBundle(
        **base,
        vehicle_versions=[VERSION | {"model": "VF 9"}],
        prices=[PRICE | QUOTE | {"version_key": "x"}],
    )
    assert bundle_blockers(bad, CATALOG) == [
        "vehicle_versions dòng 1: mẫu VF 9 không có trong catalog",
        "prices dòng 1: phiên bản x không có trong bundle",
    ]
    imported = []
    store = SimpleNamespace(import_bundle=lambda b, **kw: imported.append(b) or "b1")
    assert import_reviewed(store, good, CATALOG) == "b1" and imported == [good]
    with pytest.raises(ValueError, match="VF 9"):
        import_reviewed(store, bad, CATALOG)
