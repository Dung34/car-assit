from datetime import UTC, date, datetime

from src.domain.versions import (
    current_anywhere,
    current_versions,
    sort_date,
    succession,
    version_label,
)

RETRIEVED = datetime(2026, 11, 6, 3, 0, tzinfo=UTC)


def version(doc_id, family, *, applies=(), scope="vehicle", status="approved", **dates):
    return {
        "doc_id": doc_id,
        "doc_family": family,
        "scope": scope,
        "status": status,
        "effective_date": dates.get("effective_date"),
        "published_date": dates.get("published_date"),
        "retrieved_at": dates.get("retrieved_at", RETRIEVED),
        "applies_to": [
            {"model_key": model, "model_year_from": start, "model_year_to": end}
            for model, start, end in applies
        ],
    }


MANUALS = [
    version("m22", "vf8-manual", applies=[("vf8", 2022, 2022)], published_date=date(2022, 3, 1)),
    version("m22r2", "vf8-manual", applies=[("vf8", 2022, 2022)], published_date=date(2023, 5, 1)),
    version("m26", "vf8-manual", applies=[("vf8", 2026, 2026)], published_date=date(2026, 1, 10)),
]


def test_owner_of_old_model_year_gets_latest_revision_for_that_year():
    today = date(2026, 11, 26)
    assert current_versions(MANUALS, as_of=today, model_key="vf8", model_year=2022) == {"m22r2"}
    assert current_versions(MANUALS, as_of=today, model_key="vf8", model_year=2026) == {"m26"}
    # Không nói đời xe: bản mới nhất của family
    assert current_versions(MANUALS, as_of=today, model_key="vf8") == {"m26"}


def test_without_a_model_year_the_newest_model_year_wins_over_a_later_retrieval():
    rows = [
        version("my25", "herio", applies=[("herio", 2025, 2025)], retrieved_at=date(2026, 11, 26)),
        version("my26", "herio", applies=[("herio", 2026, 2026)], retrieved_at=date(2026, 11, 6)),
        version("all", "wb", applies=[("herio", None, None)], published_date=date(2025, 1, 1)),
    ]
    today = date(2026, 12, 3)
    assert current_versions(rows, as_of=today, model_key="herio") == {"my26", "all"}
    assert current_versions(rows, as_of=today) == {"my26", "all"}
    assert current_versions(rows, as_of=today, model_key="herio", model_year=2025) == {
        "my25",
        "all",
    }


def test_as_of_before_a_revision_returns_the_earlier_one():
    assert current_versions(MANUALS, as_of=date(2023, 1, 1), model_key="vf8") == {"m22"}
    assert current_versions(MANUALS, as_of=date(2021, 1, 1), model_key="vf8") == set()


def test_effective_date_wins_over_published_and_retrieved_dates():
    rows = [
        version("v15", "vf3-wb", applies=[("vf3", None, None)], effective_date=date(2025, 6, 1)),
        version("v16", "vf3-wb", applies=[("vf3", None, None)], published_date=date(2025, 1, 1)),
    ]
    assert current_versions(rows, as_of=date(2026, 1, 1), model_key="vf3") == {"v15"}
    assert sort_date(rows[1]) == date(2025, 1, 1)
    assert sort_date(version("x", "f")) == RETRIEVED.date()


def test_shared_documents_apply_to_every_vehicle_and_drafts_never_serve():
    rows = [
        version("policy", "shared-wp", scope="shared"),
        version("multi", "sales-1", applies=[("vf3", None, None), ("vf7", None, None)]),
        version("draft", "sales-2", applies=[("vf7", None, None)], status="draft"),
        version("retired", "theon", scope="shared", status="retired"),
    ]
    assert current_versions(rows, as_of=date(2026, 11, 26), model_key="vf7") == {
        "policy",
        "multi",
    }
    assert current_versions(rows, as_of=date(2026, 11, 26), model_key="vf9") == {"policy"}


def test_admin_marks_the_current_version_of_every_model_year():
    today = date(2026, 11, 26)
    years = {"vf8": [2022, 2026]}
    assert current_anywhere(MANUALS, as_of=today, model_years=years) == {"m22r2", "m26"}
    # Xe chưa khai báo đời: coi như không lọc đời
    assert current_anywhere(MANUALS, as_of=today, model_years={}) == {"m26"}


def test_succession_splits_current_versions_into_replaced_and_newer():
    today = date(2026, 11, 26)
    years = {"vf8": [2022, 2026]}
    revision = version(
        "m22r3", "vf8-manual", applies=[("vf8", 2022, 2022)], published_date=date(2024, 1, 1)
    )
    assert succession(revision, MANUALS, as_of=today, model_years=years) == (["m22r2"], [])
    late = version(
        "m22r0", "vf8-manual", applies=[("vf8", 2022, 2022)], published_date=date(2020, 1, 1)
    )
    assert succession(late, MANUALS, as_of=today, model_years=years) == ([], ["m22r2"])


def test_version_label_prefers_effective_date_then_selection_date():
    assert version_label(
        "vf8-manual--my2022", {"doc_family": "f", "effective_date": "2022-03-01"}
    ) == ("bản my2022, hiệu lực 01/03/2022")
    dated = {"doc_family": "f", "version": "Lần 2", "published_date": "2023-05-01"}
    assert version_label("x--r2", dated) == "bản Lần 2, ban hành 01/05/2023"
    undated = {"doc_family": "f", "retrieved_at": "2026-11-26T01:59:05Z"}
    assert version_label("x--my2025", undated) == "bản my2025"  # Ngày thu thập không ghi
    assert version_label("legacy", {"effective_date": "2022-03-01"}) is None
