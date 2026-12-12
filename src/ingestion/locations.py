"""Read, normalize and validate cached locator snapshots without network or database calls."""

import gzip
import hashlib
import json
import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import time
from pathlib import Path

from pydantic import AwareDatetime, TypeAdapter

from src.domain.locations import KNOWN_LOCATION_TYPES, Location, LocatorProvenance

NORMALIZER_VERSION = "1"
_DATETIME = TypeAdapter(AwareDatetime)


def _invalid_number(token: str):
    raise ValueError(f"Non-finite JSON number: {token}")


def load_rows(raw: bytes) -> list:
    content = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
    payload = json.loads(content, parse_constant=_invalid_number)
    if not isinstance(payload, dict) or payload.get("status", 200) != 200:
        raise ValueError("Locator source must be a successful JSON response")
    rows = payload.get("data")
    if isinstance(rows, dict) and "entity_id" in rows:
        rows = [rows]
    if not isinstance(rows, list) or not rows:
        raise ValueError("nguồn không có bản ghi nào trong 'data'")
    return rows


def parse_point(row: dict) -> tuple[float, float] | None:
    """Validate Vietnam coordinates and recognize a reversed pair."""
    try:
        lat, lng = float(row["lat"]), float(row["lng"])
    except (KeyError, TypeError, ValueError):
        return None
    if 8 <= lat <= 24 and 102 <= lng <= 110:
        return lat, lng
    if 8 <= lng <= 24 and 102 <= lat <= 110:
        return lng, lat
    return None


def _text(value) -> str | None:
    if not isinstance(value, str):
        return None
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value)).strip() or None


def _identifier(value) -> str | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return _text(value)


def _contains_nul(value) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(_contains_nul(k) or _contains_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_contains_nul(v) for v in value)
    return False


def _boolean(value, field: str, issues: list[str]) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str | int):
        text = str(value).strip().lower()
        if text in {"true", "1"}:
            return True
        if text in {"false", "0"}:
            return False
    issues.append(f"invalid_boolean:{field}")
    return None


def _clock(value, field: str, issues: list[str]) -> str | None:
    if value is None or value == "":
        return None
    try:
        parsed = time.fromisoformat(str(value))
        if parsed.tzinfo is not None:
            raise ValueError("A local opening time must not have a timezone")
        return parsed.isoformat(timespec="seconds" if parsed.second else "minutes")
    except ValueError:
        issues.append(f"invalid_time:{field}")
        return None


def normalize_location(row: dict, provenance: LocatorProvenance) -> Location:
    if not isinstance(row, dict) or _contains_nul(row):
        raise ValueError("Row must be an object without NUL characters")
    entity_id, name = _identifier(row.get("entity_id")), _text(row.get("name"))
    if not entity_id or not name:
        raise ValueError("Missing entity_id or name")
    issues: list[str] = []
    detail = row.get("data") if isinstance(row.get("data"), dict) else {}
    crm = detail.get("incident_data") if isinstance(detail.get("incident_data"), dict) else {}
    kinds = row.get("multiple_type")
    if not isinstance(kinds, list):
        kinds = [row.get("type")]
        issues.append("missing_multiple_type")
    codes = sorted({code for value in kinds if (code := _identifier(value))})
    if any(_identifier(value) is None for value in kinds):
        issues.append("invalid_type_code")
    if not codes:
        issues.append("missing_type_codes")
    if any(code not in KNOWN_LOCATION_TYPES for code in codes):
        issues.append("unknown_type_code")
    point = parse_point(row)
    if point is None:
        issues.append("invalid_or_missing_coordinates")
    elif float(row["lat"]) != point[0]:
        issues.append("swapped_coordinates")
    address = _text(row.get("address"))
    if not address:
        issues.append("missing_address")

    hours = {}
    for kind, nested_keys in (
        ("sales", ("opentimesales", "closetimesales")),
        ("service", ("opentimeservice", "closetimeservice")),
    ):
        schedule = {}
        for boundary, nested_key in zip(("open", "close"), nested_keys, strict=True):
            field = f"{boundary}_time_{kind}"
            outer = _clock(row.get(field), field, issues)
            inner = _clock(detail.get(nested_key), nested_key, issues)
            if outer and inner and outer != inner:
                issues.append(f"conflicting_time:{field}")
            schedule[boundary] = outer or inner
            crm_key = ("Open" if boundary == "open" else "Close") + (
                "TimeSales__c" if kind == "sales" else "Time__c"
            )
            if crm.get(crm_key) and schedule[boundary]:
                crm_clock = str(crm[crm_key]).split(".")[0].removesuffix("Z")
                if crm_clock[:5] != schedule[boundary][:5]:
                    issues.append(f"conflicting_time:{crm_key}")
        if any(schedule.values()):
            if not all(schedule.values()):
                issues.append(f"incomplete_hours:{kind}")
            hours[kind] = schedule
    for boundary, field in (
        ("break_open", "openbreaktimeservice"),
        ("break_close", "closebreaktimeservice"),
    ):
        value = _clock(detail.get(field), field, issues)
        if value:
            hours.setdefault("service", {})[boundary] = value
    if hours:
        hours["timezone"] = "Asia/Ho_Chi_Minh"

    attributes = {
        key: row[key]
        for key in (
            "store_id",
            "code",
            "type",
            "category_name",
            "category_slug",
            "store_type",
            "store_model",
            "get_direction",
            "button_action",
            "access_type",
            "party_id",
            "charging_status",
            "charging_avaiable_date",
        )
        if row.get(key) is not None and row.get(key) != ""
    }
    for target, container, key in (
        ("dong_son", row, "dong_son"),
        ("charging_publish", row, "charging_publish"),
        ("parking_fee", row, "parking_fee"),
        ("has_link", row, "has_link"),
        ("booking", detail, "booking"),
        ("charging", detail, "charging"),
        ("test_drive", detail, "testDrive"),
        ("allow_pickup_vehicle", detail, "allowPickupVehicle"),
    ):
        if container.get(key) is not None and container.get(key) != "":
            attributes[target] = _boolean(container[key], key, issues)
    for target, key in (
        ("name_i18n", "storeName"),
        ("address_i18n", "storeAddress"),
        ("description_i18n", "storeDescription"),
    ):
        if isinstance(detail.get(key), dict):
            attributes[target] = detail[key]
    source_admin_codes = {
        key: value
        for container, keys in (
            (row, ("province_id", "district_id")),
            (detail, ("cityCode", "districtCode", "wardName")),
        )
        for key in keys
        if (value := container.get(key)) is not None and value != ""
    }
    active = _boolean(row.get("status"), "status", issues)
    if "Is_Active__c" in crm:
        crm_active = _boolean(crm["Is_Active__c"], "Is_Active__c", issues)
        if active is not None and crm_active is not None and active != crm_active:
            issues.append("conflicting_active_status")
        active = crm_active
    modified = None
    if crm.get("LastModifiedDate"):
        try:
            modified = _DATETIME.validate_python(crm["LastModifiedDate"])
        except ValueError:
            issues.append("invalid_source_updated_at")
    fields = {
        "entity_id": entity_id,
        "name": name,
        "address": address,
        "type_codes": codes,
        "latitude": point[0] if point else None,
        "longitude": point[1] if point else None,
        "hotline": _text(row.get("hotline")),
        "service_hotline": _text(row.get("hotline_xdv")) or _text(detail.get("hotlineservice")),
        "is_active": active,
        "hours": hours,
        "attributes": attributes,
        "source_admin_codes": source_admin_codes,
        "needs_review": bool(issues),
        "quality_issues": sorted(set(issues)),
    }
    digest = hashlib.sha256(
        json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    attributes["_provenance"] = {
        "snapshot_sha256": provenance.checksum_sha256,
        "normalizer_version": NORMALIZER_VERSION,
    }
    return Location(
        **fields,
        content_hash=digest,
        source_url=provenance.source,
        source_updated_at=modified,
        retrieved_at=provenance.retrieved_at,
        raw_payload=row,
    )


@dataclass
class PreparedLocations:
    records: list[Location]
    rejected: list[dict]
    source_rows: int
    duplicate_rows: int
    provenance: LocatorProvenance


def prepare_locations(path: Path, provenance_path: Path) -> PreparedLocations:
    raw = path.read_bytes()
    provenance = LocatorProvenance.model_validate_json(provenance_path.read_bytes())
    if hashlib.sha256(raw).hexdigest() != provenance.checksum_sha256:
        raise ValueError("Locator source checksum does not match provenance")
    rows = load_rows(raw)
    if len(rows) != provenance.source_rows:
        raise ValueError("Locator row count does not match provenance")
    records: dict[str, Location] = {}
    row_numbers: dict[str, int] = {}
    rejected, conflicting, duplicate_rows = [], set(), 0
    for index, row in enumerate(rows, 1):
        try:
            record = normalize_location(row, provenance)
        except ValueError as exc:
            rejected.append({"row": index, "reason": str(exc), "raw_payload": row})
            continue
        if record.entity_id in conflicting:
            rejected.append(
                {"row": index, "reason": "conflicting_duplicate_id", "raw_payload": row}
            )
            continue
        previous = records.get(record.entity_id)
        if previous is None:
            records[record.entity_id] = record
            row_numbers[record.entity_id] = index
        elif previous.content_hash == record.content_hash:
            duplicate_rows += 1
        else:
            rejected.extend(
                [
                    {
                        "row": row_numbers[record.entity_id],
                        "reason": "conflicting_duplicate_id",
                        "raw_payload": previous.raw_payload,
                    },
                    {"row": index, "reason": "conflicting_duplicate_id", "raw_payload": row},
                ]
            )
            del records[record.entity_id]
            conflicting.add(record.entity_id)
    return PreparedLocations(
        list(records.values()), rejected, len(rows), duplicate_rows, provenance
    )


def locator_provenance_path(path: Path) -> Path:
    name = path.name.removesuffix(".gz").removesuffix(".json")
    return path.with_name(f"{name}.meta.json")


def write_jsonl(path: Path, records) -> None:
    """Stream large artifacts to a temporary file, then replace atomically."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, mode="w", encoding="utf-8", newline="\n", delete=False
        ) as stream:
            temporary = stream.name
            for record in records:
                stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)
