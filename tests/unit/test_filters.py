from datetime import date

import pytest

from src.core.errors import RetrievalError
from src.domain.documents import DocType, SearchFilter, VehicleGroup
from src.retrieval.filters import allowed_doc_ids

DOCS = {
    "vf3-manual": {
        "doc_type": "manual",
        "model": "VF 3",
        "model_year": 2026,
        "language": "vi",
        "vehicle_group": "MINICAR",
    },
    "vf3-warranty": {
        "doc_type": "warranty_policy",
        "model": "VF 3",
        "model_year": None,
        "language": "vi",
        "vehicle_group": "MINICAR",
    },
    "theon-manual": {
        "doc_type": "manual",
        "model": "Theon",
        "model_year": 2021,
        "language": "vi",
        "vehicle_group": None,
    },
    "general": {
        "doc_type": "faq",
        "model": None,
        "model_year": None,
        "language": "vi",
        "vehicle_group": None,
    },
}


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        (SearchFilter(model="VF 3"), {"vf3-manual", "vf3-warranty", "general"}),
        (SearchFilter(model="vf3"), {"vf3-manual", "vf3-warranty", "general"}),
        (SearchFilter(model="Theon"), {"theon-manual", "general"}),
        (SearchFilter(model="VF 3", model_year=2025), {"vf3-warranty", "general"}),
        (SearchFilter(model="VF 3", doc_type=[DocType.MANUAL]), {"vf3-manual"}),
        (
            SearchFilter(vehicle_group=VehicleGroup.MINICAR),
            {"vf3-manual", "vf3-warranty", "general"},
        ),
        (SearchFilter(doc_ids=["vf3-manual", "theon-manual"], model="Theon"), {"theon-manual"}),
        (SearchFilter(model="VF 9"), {"general"}),
    ],
)
def test_metadata_filters(filters, expected):
    assert allowed_doc_ids(filters, DOCS) == expected


def test_no_filter_means_no_restriction():
    assert allowed_doc_ids(None, DOCS) is None
    assert allowed_doc_ids(SearchFilter(), DOCS) is None


def test_doc_ids_only_needs_no_catalog():
    assert allowed_doc_ids(SearchFilter(doc_ids=["a"])) == {"a"}
    assert allowed_doc_ids(SearchFilter(doc_ids=[])) == set()


def test_metadata_filter_without_catalog_fails_instead_of_mixing_vehicles():
    with pytest.raises(RetrievalError):
        allowed_doc_ids(SearchFilter(model="VF 3"), {})


# Danh mục có thông tin phiên bản (docs/DATA.md): applicability + bản hiện hành mỗi family
def _versioned(doc_id, family, applies=(), scope="vehicle", **fields):
    return doc_id, {
        "doc_type": "manual",
        "language": "vi",
        "doc_family": family,
        "scope": scope,
        "status": "approved",
        "retrieved_at": "2026-11-06T00:00:00+00:00",
        "applies_to": [
            {
                "model_key": key,
                "name": name,
                "aliases": aliases,
                "group": "SUV",
                "model_year_from": start,
                "model_year_to": end,
            }
            for key, name, aliases, start, end in applies
        ],
    } | fields


VF8 = ("vf8", "VF 8", ["VF8"])
VERSIONED = dict(
    [
        _versioned("m22", "vf8-manual", [(*VF8, 2022, 2022)], published_date="2022-03-01"),
        _versioned("m22r2", "vf8-manual", [(*VF8, 2022, 2022)], published_date="2023-05-01"),
        _versioned("m26", "vf8-manual", [(*VF8, 2026, 2026)], published_date="2026-01-10"),
        _versioned("policy", "shared-policy", scope="shared"),
        _versioned("vf3-wb", "vf3-wb", [("vf3", "VF 3", ["VF3"], None, None)]),
    ]
)


def test_versioned_catalog_serves_current_version_of_each_family_without_filters():
    assert allowed_doc_ids(None, VERSIONED) == {"m26", "policy", "vf3-wb"}


def test_model_year_picks_latest_revision_for_that_year_and_keeps_shared_documents():
    filters = SearchFilter(model="VF8", model_year=2022)
    assert allowed_doc_ids(filters, VERSIONED) == {"m22r2", "policy"}


def test_as_of_before_a_revision_returns_the_earlier_version():
    filters = SearchFilter(model="vf8", model_year=2022, as_of=date(2022, 12, 31))
    # Chính sách chung chỉ có bản lấy ngày 2026-11-06: chưa tồn tại tại as_of nên không chọn
    assert allowed_doc_ids(filters, VERSIONED) == {"m22"}


def test_all_versions_keeps_superseded_versions_but_not_future_ones():
    filters = SearchFilter(model="VF 8", all_versions=True, as_of=date(2025, 1, 1))
    assert allowed_doc_ids(filters, VERSIONED) == {"m22", "m22r2"}  # m26, policy: chưa có
    filters = SearchFilter(model="VF 8", model_year=2022, all_versions=True)
    assert allowed_doc_ids(filters, VERSIONED) == {"m22", "m22r2", "policy"}


def test_vehicle_group_and_explicit_ids_intersect_with_applicability():
    assert allowed_doc_ids(SearchFilter(vehicle_group="MINICAR"), VERSIONED) == {"policy"}
    assert allowed_doc_ids(SearchFilter(doc_ids=["m22", "m26"]), VERSIONED) == {"m26"}


def test_unregistered_documents_keep_metadata_filtering_in_a_mixed_catalog():
    catalog = dict(VERSIONED) | {
        "fadil": {"doc_type": "manual", "language": "vi", "model": "Fadil", "model_year": 2019},
        "native": {"doc_type": "manual", "language": "vi", "model": "VF 9"},
    }
    assert allowed_doc_ids(SearchFilter(model="Fadil"), catalog) == {"fadil", "policy"}
