"""Location records are independent of the PDF/Markdown document contract."""

from dataclasses import dataclass

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue

LOCATION_SOURCE = "vinfast_locator"
LOCATION_GROUPS = {
    "showrooms": {"2471": "car", "2472": "escooter"},
    "service_workshops": {
        "2473": "car",
        "2474": "escooter",
        "2479": "car_partner",
        "2480": "bus",
        "2481": "gsm",
    },
    "charging_stations": {"2444": "car", "2445": "escooter"},
    "battery_swap_stations": {"5841": "battery_swap"},
}
KNOWN_LOCATION_TYPES = frozenset(code for group in LOCATION_GROUPS.values() for code in group)


class LocatorProvenance(BaseModel):
    """Accept legacy scraper provenance as well as the raw sidecar."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    source: str = Field(min_length=1)
    source_rows: int = Field(gt=0)
    checksum_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    retrieved_at: AwareDatetime


class Location(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str = LOCATION_SOURCE
    entity_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    address: str | None = None
    type_codes: list[str]
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    hotline: str | None = None
    service_hotline: str | None = None
    is_active: bool | None = None
    hours: dict[str, JsonValue] = Field(default_factory=dict)
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    source_admin_codes: dict[str, JsonValue] = Field(default_factory=dict)
    source_url: str
    source_updated_at: AwareDatetime | None = None
    retrieved_at: AwareDatetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    needs_review: bool = False
    quality_issues: list[str] = Field(default_factory=list)
    raw_payload: dict[str, JsonValue]


@dataclass(frozen=True)
class LocationWriteResult:
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    stale: int = 0
