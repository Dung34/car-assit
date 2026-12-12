import copy
import gzip
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import SQLAlchemyError

from scripts import ingest_locations
from scripts.scape import locators
from src.domain.locations import LocatorProvenance
from src.ingestion.locations import normalize_location, prepare_locations


def source(path, meta):
    raw = path.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)["data"], LocatorProvenance.model_validate_json(meta.read_bytes())


def test_normalize_preserves_types_phones_raw_and_source_codes(make_locator_snapshot):
    path, meta = make_locator_snapshot()
    rows, provenance = source(path, meta)
    original = copy.deepcopy(rows[0])
    record = normalize_location(rows[0], provenance)
    assert record.type_codes == ["2471", "2473"]
    assert record.hotline == "0900000000"
    assert record.service_hotline == "1900000000"
    assert record.latitude == 21.02 and record.longitude == 105.84
    assert record.is_active is True
    assert record.hours["service"] == {"open": "08:00", "close": "18:00"}
    assert record.source_admin_codes == {
        "province_id": "source-province",
        "district_id": "source-district",
    }
    assert not record.needs_review
    assert record.raw_payload == rows[0] == original


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("False", False),
        ("false", False),
        (False, False),
        ("0", False),
        (None, None),
        ("True", True),
    ],
)
def test_boolean_strings_are_not_python_truthiness(make_locator_snapshot, value, expected):
    path, meta = make_locator_snapshot()
    rows, provenance = source(path, meta)
    rows[0]["status"] = value
    rows[0]["parking_fee"] = value
    record = normalize_location(rows[0], provenance)
    assert record.is_active is expected
    if value is not None:
        assert record.attributes["parking_fee"] is expected


@pytest.mark.parametrize(
    ("coordinates", "expected", "issue"),
    [
        (("105.84", "21.02"), (21.02, 105.84), "swapped_coordinates"),
        (("bad", "105.84"), (None, None), "invalid_or_missing_coordinates"),
        ((None, "105.84"), (None, None), "invalid_or_missing_coordinates"),
    ],
)
def test_bad_coordinates_keep_location_with_review(
    make_locator_snapshot, coordinates, expected, issue
):
    path, meta = make_locator_snapshot()
    rows, provenance = source(path, meta)
    rows[0]["lat"], rows[0]["lng"] = coordinates
    record = normalize_location(rows[0], provenance)
    assert (record.latitude, record.longitude) == expected
    assert record.needs_review and issue in record.quality_issues


def test_detail_conflicts_and_break_times_are_retained(make_locator_snapshot):
    path, meta = make_locator_snapshot()
    rows, provenance = source(path, meta)
    rows[0]["data"] = {
        "booking": "True",
        "testDrive": "False",
        "cityCode": "68",
        "districtCode": "23095",
        "openbreaktimeservice": "12:00",
        "closebreaktimeservice": "14:00",
        "incident_data": {
            "OpenTime__c": "00:00:00.000Z",
            "LastModifiedDate": "2026-11-05T06:00:09.000+0000",
        },
    }
    record = normalize_location(rows[0], provenance)
    assert record.attributes["booking"] is True
    assert record.attributes["test_drive"] is False
    assert record.hours["service"]["break_open"] == "12:00"
    assert record.source_admin_codes["cityCode"] == "68"
    assert record.source_updated_at.isoformat() == "2026-11-05T06:00:09+00:00"
    assert "conflicting_time:OpenTime__c" in record.quality_issues


def test_hash_ignores_acquisition_metadata_but_detects_business_changes(make_locator_snapshot):
    path, meta = make_locator_snapshot()
    rows, provenance = source(path, meta)
    first = normalize_location(rows[0], provenance)
    newer = provenance.model_copy(
        update={
            "retrieved_at": provenance.retrieved_at + timedelta(days=1),
            "checksum_sha256": "f" * 64,
        }
    )
    assert normalize_location(rows[0], newer).content_hash == first.content_hash
    rows[0]["multiple_type"] = ["2471", "2473"]
    assert normalize_location(rows[0], provenance).content_hash == first.content_hash
    rows[0]["hotline"] = "0900000001"
    assert normalize_location(rows[0], provenance).content_hash != first.content_hash


def test_prepare_gzip_checksum_and_count(make_locator_snapshot):
    path, meta = make_locator_snapshot(compressed=True)
    assert len(prepare_locations(path, meta).records) == 1
    payload = json.loads(meta.read_text())
    payload["source_rows"] = 2
    meta.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="row count"):
        prepare_locations(path, meta)
    path.write_bytes(path.read_bytes() + b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        prepare_locations(path, meta)


def test_duplicate_conflicts_are_quarantined_without_arbitrary_last_wins(make_locator_snapshot):
    path, meta = make_locator_snapshot()
    rows, _ = source(path, meta)
    row = rows[0]
    path, meta = make_locator_snapshot(
        [row, row, {**row, "name": "Conflicting"}, {**row, "entity_id": "fixture-2"}]
    )
    prepared = prepare_locations(path, meta)
    assert [record.entity_id for record in prepared.records] == ["fixture-2"]
    assert prepared.duplicate_rows == 1
    assert [rejected["row"] for rejected in prepared.rejected] == [1, 3]


def test_partial_bad_rows_do_not_discard_valid_locations(make_locator_snapshot):
    path, meta = make_locator_snapshot()
    rows, _ = source(path, meta)
    path, meta = make_locator_snapshot([rows[0], {"name": "No ID"}, 123])
    prepared = prepare_locations(path, meta)
    assert len(prepared.records) == 1
    assert len(prepared.rejected) == 2


def test_dry_run_never_connects_to_database(monkeypatch, make_locator_snapshot, tmp_path, capsys):
    path, _ = make_locator_snapshot()
    monkeypatch.setattr(
        ingest_locations,
        "get_settings",
        lambda: SimpleNamespace(database_url=None, data_dir=tmp_path),
    )
    monkeypatch.setattr(
        ingest_locations, "make_engine", lambda *a: pytest.fail("Dry-run must not connect")
    )
    assert ingest_locations.main(["--input", str(path), "--dry-run"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["accepted"] == 1 and report["status"] == "dry_run"
    artifacts = tmp_path / "processed/vinfast_locators/ingest" / report["run_id"]
    assert len((artifacts / "normalized.jsonl").read_text().splitlines()) == 1
    assert (artifacts / "rejected.jsonl").read_text() == ""


def test_all_rejected_still_writes_report_without_database(
    monkeypatch, make_locator_snapshot, tmp_path, capsys
):
    path, _ = make_locator_snapshot([{"name": "No ID"}])
    monkeypatch.setattr(
        ingest_locations,
        "get_settings",
        lambda: SimpleNamespace(database_url=None, data_dir=tmp_path),
    )
    assert ingest_locations.main(["--input", str(path), "--dry-run"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "rejected" and report["rejected"] == 1


def test_database_setup_failure_has_report_without_leaking_credentials(
    monkeypatch, make_locator_snapshot, tmp_path, capsys
):
    path, _ = make_locator_snapshot()
    monkeypatch.setattr(
        ingest_locations,
        "get_settings",
        lambda: SimpleNamespace(database_url="secret-connection", data_dir=tmp_path),
    )

    def broken_engine(url):
        raise SQLAlchemyError("secret-connection password=secret")

    monkeypatch.setattr(ingest_locations, "make_engine", broken_engine)
    assert ingest_locations.main(["--input", str(path)]) == 1
    assert "secret" not in capsys.readouterr().err
    reports = list((tmp_path / "processed/vinfast_locators/ingest").glob("*/report.json"))
    assert len(reports) == 1
    assert json.loads(reports[0].read_text())["status"] == "database_error"


def test_scraper_caches_gzip_bytes_with_matching_sidecar(
    monkeypatch, make_locator_snapshot, tmp_path, capfd
):
    path, _ = make_locator_snapshot(compressed=True)
    raw = path.read_bytes()
    responses = iter(
        [json.dumps({"full": "fixture.json.gz", "count": 1, "generation": "fixture"}).encode(), raw]
    )
    monkeypatch.setattr(locators, "fetch", lambda url: next(responses))
    monkeypatch.setattr(
        locators, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path / "data")
    )
    assert locators.main([]) == 0
    cached = tmp_path / "data/raw/vinfast_locators/vinfast-locators-fixture.json.gz"
    assert cached.read_bytes() == raw
    assert (
        len(
            prepare_locations(
                cached, cached.with_name("vinfast-locators-fixture.meta.json")
            ).records
        )
        == 1
    )
