import pytest
from pydantic import ValidationError

from src.domain.documents import Document
from src.domain.registry import Applicability, DocumentVersion, Family, Registry, VehicleModel

VF3 = VehicleModel(model_key="vf3", name="VF 3", group="MINICAR", model_years=[2024, 2026])
MANUALS = Family(doc_family="vf3-owner-manual-vi", doc_type="manual", title="HDSD", scope="vehicle")
SHARED = Family(
    doc_family="shared-warranty-policy-vi", doc_type="warranty_policy", title="BH", scope="shared"
)


def version(doc_id, checksum="a", **fields):
    return DocumentVersion(
        doc_id=doc_id,
        title="t",
        source_uri="https://vinfastauto.com/x",
        format="pdf",
        checksum_sha256=checksum * 64,
        retrieved_at="2026-11-06T10:00:00+07:00",
        **fields,
    )


def test_registry_accepts_versions_of_one_family_for_different_model_years():
    registry = Registry(
        vehicles=[VF3],
        families=[MANUALS],
        documents=[
            version("vf3-owner-manual-vi--my2024", "a", applies_to=[{"model": "vf3"}]),
            version(
                "vf3-owner-manual-vi--my2026",
                "b",
                legacy_ids=["vinfast-vf3-2026-manual-vi"],
                applies_to=[{"model": "vf3", "from_year": 2026, "to_year": 2026}],
            ),
        ],
    )
    assert {d.doc_family for d in registry.documents} == {"vf3-owner-manual-vi"}


@pytest.mark.parametrize(
    ("documents", "message"),
    [
        ([version("vf3-brochure-vi--v1", applies_to=[{"model": "vf3"}])], "chưa khai báo family"),
        ([version("vf3-owner-manual-vi--my2026")], "scope vehicle cần applies_to"),
        (
            [version("vf3-owner-manual-vi--my2026", applies_to=[{"model": "vf9"}])],
            "chưa khai báo",
        ),
        (
            [version("shared-warranty-policy-vi--2026-11-06", applies_to=[{"model": "vf3"}])],
            "áp dụng mọi xe",
        ),
        (
            [
                version("vf3-owner-manual-vi--my2024", "a", applies_to=[{"model": "vf3"}]),
                version("vf3-owner-manual-vi--my2026", "a", applies_to=[{"model": "vf3"}]),
            ],
            "checksum_sha256 lặp",
        ),
        (
            [
                version("vf3-owner-manual-vi--my2024", "a", applies_to=[{"model": "vf3"}]),
                version(
                    "vf3-owner-manual-vi--my2026",
                    "b",
                    legacy_ids=["vf3-owner-manual-vi--my2024"],
                    applies_to=[{"model": "vf3"}],
                ),
            ],
            "trùng doc_id hiện hành",
        ),
    ],
)
def test_registry_rejects_broken_references(documents, message):
    with pytest.raises(ValidationError, match=message):
        Registry(vehicles=[VF3], families=[MANUALS, SHARED], documents=documents)


def test_version_requires_family_separator_and_ordered_years():
    with pytest.raises(ValidationError):
        version("vinfast-vf3-2026-manual-vi")
    with pytest.raises(ValidationError, match="from_year > to_year"):
        Applicability(model="vf3", from_year=2026, to_year=2024)


def test_legacy_and_versioned_doc_ids_both_fit_document_contract():
    for doc_id in ("vinfast-vf3-2026-manual-vi", "vf3-warranty-book-vi--v1-5"):
        assert (
            Document(
                doc_id=doc_id,
                title="t",
                source_uri="https://x",
                format="pdf",
                doc_type="manual",
                checksum_sha256="a" * 64,
                retrieved_at="2026-11-06T10:00:00+07:00",
            ).doc_id
            == doc_id
        )
