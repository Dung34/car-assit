"""Dữ liệu nghiệp vụ đã đối chiếu nguồn; không suy số liệu từ văn bản LLM sinh."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DateBasis = Literal["invoice_date", "deposit_date", "booking_date", "purchase_date", "unspecified"]
FEE_TYPES = (
    "registration_tax",
    "plate_fee",
    "road_maintenance_fee_1y",
    "compulsory_insurance_1y",
    "inspection_fee",  # giá dịch vụ kiểm định / cấp giấy khi miễn kiểm định lần đầu (có VAT)
    "inspection_certificate_fee",  # lệ phí cấp giấy chứng nhận kiểm định (không VAT)
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class SourceRow(StrictModel):
    source_locator: str = Field(min_length=1, max_length=500)
    source_quote: str = Field(min_length=1, max_length=4000)
    from_image: bool = False


LINE_KEY = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


class VehicleVersion(SourceRow):
    model: str = Field(min_length=1)
    version_key: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    version_name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list, max_length=30)
    # Đời xe (vd. VF 8 vs VF 8 All New): màu, ưu đãi, mô tả gắn theo đời. None = mẫu chỉ có một đời.
    line_key: str | None = Field(default=None, pattern=LINE_KEY)
    line_name: str | None = None

    @model_validator(mode="after")
    def line(self):
        if (self.line_key is None) != (self.line_name is None):
            raise ValueError("line_key và line_name phải cùng có hoặc cùng None")
        return self


class Price(SourceRow):
    version_key: str
    list_price_vnd: int = Field(gt=0)
    vat_included: bool | None = None
    valid_from: date
    valid_to: date | None = None
    date_basis: DateBasis = "unspecified"
    condition: str = ""
    choice_group: str | None = None

    @model_validator(mode="after")
    def dates(self):
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValueError("valid_to trước valid_from")
        return self


class Spec(SourceRow):
    model: str
    version_key: str | None = None
    attribute: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    variant: str | None = None
    test_cycle: str | None = None
    value_num: Decimal | None = None
    value_text: str | None = None
    value_list: list[str] | None = None
    unit: str | None = None
    raw_value: str = Field(min_length=1)

    @model_validator(mode="after")
    def value(self):
        if sum(x is not None for x in (self.value_num, self.value_text, self.value_list)) != 1:
            raise ValueError("Thông số cần đúng một value_num/value_text/value_list")
        return self


class WarrantyRule(SourceRow):
    model: str
    component_group: str
    aliases: list[str] = Field(default_factory=list)
    max_months: int | None = Field(default=None, gt=0)
    max_km: int | None = Field(default=None, gt=0)
    limit_logic: Literal["whichever_first", "months_only", "km_only"] = "whichever_first"
    start_basis: Literal["purchase_date", "activation_date"] = "purchase_date"

    @model_validator(mode="after")
    def limits(self):
        if self.limit_logic != "km_only" and self.max_months is None:
            raise ValueError("Thiếu giới hạn tháng")
        if self.limit_logic != "months_only" and self.max_km is None:
            raise ValueError("Thiếu giới hạn km")
        return self


class WarrantyExclusion(SourceRow):
    model: str
    component_group: str | None = None
    condition_key: str


class MaintenanceColumn(StrictModel):
    km: int | None = Field(default=None, gt=0)
    months: int | None = Field(default=None, gt=0)


class MaintenanceSchedule(SourceRow):
    model: str = Field(min_length=1)
    schedule_key: str = Field(min_length=1)
    powertrain: Literal["ev", "ice"]
    columns: list[MaintenanceColumn] = Field(min_length=1)
    repeat_km: int | None = Field(default=None, gt=0)
    repeat_months: int | None = Field(default=None, gt=0)
    repeat_raw: str | None = None


_RULE_FIELDS = {
    "milestone": ("milestone_km", "milestone_months"),
    "interval": ("every_km", "every_months", "first_km", "first_months"),
    "once": ("at_km", "at_months"),
    "note": (),
}


class MaintenanceItem(SourceRow):
    """Một rule của lịch đã duyệt; số liệu chỉ nằm ở các cột của `rule_kind` đó."""

    model: str = Field(min_length=1)
    schedule_key: str = Field(min_length=1)
    item: str = Field(min_length=1)
    item_group: str | None = None
    equipped_only: bool = False
    rule_kind: Literal["milestone", "interval", "once", "note"]
    action: Literal["inspect", "replace", "note"]
    condition: Literal["normal", "severe"] = "normal"
    milestone_km: int | None = Field(default=None, ge=0)
    milestone_months: int | None = Field(default=None, ge=0)
    every_km: int | None = Field(default=None, gt=0)
    every_months: int | None = Field(default=None, gt=0)
    first_km: int | None = Field(default=None, gt=0)
    first_months: int | None = Field(default=None, gt=0)
    at_km: int | None = Field(default=None, gt=0)
    at_months: int | None = Field(default=None, gt=0)
    raw_value: str

    @model_validator(mode="after")
    def rule_shape(self):
        own = _RULE_FIELDS[self.rule_kind]
        foreign = [
            f for kind, names in _RULE_FIELDS.items() if kind != self.rule_kind for f in names
        ]
        if any(getattr(self, f) is not None for f in foreign):
            raise ValueError(f"Rule {self.rule_kind} chỉ dùng các cột {own}")
        if (self.action == "note") != (self.rule_kind == "note"):
            raise ValueError("action note chỉ đi với rule_kind note")
        required = {
            "milestone": own,
            "interval": ("every_km", "every_months"),
            "once": own,
        }.get(self.rule_kind, ())
        if required and all(getattr(self, f) is None for f in required):
            raise ValueError(f"Rule {self.rule_kind} cần một trong {required}")
        return self


class FeeRule(SourceRow):
    fee_type: Literal[
        "registration_tax",
        "plate_fee",
        "road_maintenance_fee_1y",
        "compulsory_insurance_1y",
        "inspection_fee",
        "inspection_certificate_fee",
    ]
    region: str = "*"
    vehicle_class: str
    calc: Literal["rate_of_price", "fixed_vnd"]
    rate: Decimal | None = Field(default=None, ge=0, le=1)
    amount_vnd: int | None = Field(default=None, ge=0)
    valid_from: date
    valid_to: date | None = None
    condition: str = ""

    @model_validator(mode="after")
    def calculation(self):
        if self.calc == "rate_of_price" and (self.rate is None or self.amount_vnd is not None):
            raise ValueError("rate_of_price cần rate, không nhận amount_vnd")
        if self.calc == "fixed_vnd" and (self.amount_vnd is None or self.rate is not None):
            raise ValueError("fixed_vnd cần amount_vnd, không nhận rate")
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValueError("Khoảng phí không hợp lệ")
        return self


class VehicleColor(SourceRow):
    """Màu theo trang nguồn. Không tự đặt tên màu khi nguồn chỉ có mã hex hoặc ảnh mẫu."""

    model: str = Field(min_length=1)
    line_key: str | None = Field(default=None, pattern=LINE_KEY)
    version_key: str | None = None
    color_group: Literal["basic", "advanced"]
    color_name: str | None = None
    hex: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{3,8}$")
    swatch_uri: str | None = None
    image_uri: str | None = None
    surcharge_vnd: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def identity(self):
        if not (self.color_name or self.hex or self.swatch_uri):
            raise ValueError("Màu cần color_name, hex hoặc swatch_uri")
        return self


class Promotion(SourceRow):
    """Ưu đãi theo mẫu/phiên bản. valid_to None = nguồn không ghi hạn kết thúc."""

    model: str = Field(min_length=1)
    line_key: str | None = Field(default=None, pattern=LINE_KEY)
    version_key: str | None = None
    title: str = Field(min_length=1, max_length=500)
    benefit_type: Literal[
        "discount_percent", "discount_vnd", "fee_waiver", "free_service", "gift", "other"
    ]
    percent: Decimal | None = Field(default=None, gt=0, le=100)
    amount_vnd: int | None = Field(default=None, gt=0)
    up_to: bool = False  # "giảm tới": mức tối đa, không phải mức chắc chắn
    eligibility: str = ""
    valid_from: date
    valid_to: date | None = None

    @model_validator(mode="after")
    def benefit(self):
        if self.percent is not None and self.amount_vnd is not None:
            raise ValueError("Ưu đãi chỉ nhận percent hoặc amount_vnd")
        if self.benefit_type == "discount_percent" and self.percent is None:
            raise ValueError("discount_percent cần percent")
        if self.benefit_type == "discount_vnd" and self.amount_vnd is None:
            raise ValueError("discount_vnd cần amount_vnd")
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValueError("valid_to trước valid_from")
        return self


class VehicleSection(SourceRow):
    """Đoạn mô tả nguyên văn theo mục của trang xe; tool trả nguyên mục, không tìm gần đúng."""

    model: str = Field(min_length=1)
    line_key: str | None = Field(default=None, pattern=LINE_KEY)
    section: Literal["overview", "exterior", "interior", "safety", "performance"]
    seq: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=4000)


class VehicleImage(SourceRow):
    """Ảnh xe đã tải về máy (chỉ màu, ngoại thất, nội thất); không chú thích nội dung ảnh.

    Ảnh màu có cùng `source_locator` với dòng `colors` của màu đó; ảnh ngoại/nội thất gắn theo
    (mẫu, đời, mục) như `vehicle_sections`. `local_path` tương đối với DATA_DIR.
    """

    model: str = Field(min_length=1)
    line_key: str | None = Field(default=None, pattern=LINE_KEY)
    context: Literal["color", "exterior", "interior"]
    seq: int = Field(ge=0)
    local_path: str = Field(min_length=1, max_length=500)
    checksum_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_type: Literal["image/png", "image/jpeg", "image/webp", "image/gif"]

    @model_validator(mode="after")
    def relative_path(self):
        if self.local_path.startswith("/") or ".." in self.local_path.split("/"):
            raise ValueError("local_path phải là đường dẫn tương đối trong DATA_DIR")
        return self


FACT_MODELS = {
    "vehicle_versions": VehicleVersion,
    "prices": Price,
    "specs": Spec,
    "warranty_rules": WarrantyRule,
    "warranty_exclusions": WarrantyExclusion,
    "maintenance_schedules": MaintenanceSchedule,
    "maintenance_items": MaintenanceItem,
    "fee_rules": FeeRule,
    "colors": VehicleColor,
    "promotions": Promotion,
    "vehicle_sections": VehicleSection,
    "vehicle_images": VehicleImage,
}


class ReviewedBundle(StrictModel):
    """Bảng đã được người nhập đối chiếu với tài liệu được ingest trước đó."""

    doc_id: str
    checksum_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    doc_family: str = Field(min_length=1)
    source_tier: Literal["official", "synthetic"] = "official"
    reviewed_by: str = Field(min_length=1, max_length=100)
    extractor_version: str = Field(min_length=1, max_length=100)
    valid_from: date | None = None
    validity_review_status: Literal["reviewed"] = "reviewed"
    vehicle_versions: list[VehicleVersion] = Field(default_factory=list)
    prices: list[Price] = Field(default_factory=list)
    specs: list[Spec] = Field(default_factory=list)
    warranty_rules: list[WarrantyRule] = Field(default_factory=list)
    warranty_exclusions: list[WarrantyExclusion] = Field(default_factory=list)
    maintenance_schedules: list[MaintenanceSchedule] = Field(default_factory=list)
    maintenance_items: list[MaintenanceItem] = Field(default_factory=list)
    fee_rules: list[FeeRule] = Field(default_factory=list)
    colors: list[VehicleColor] = Field(default_factory=list)
    promotions: list[Promotion] = Field(default_factory=list)
    vehicle_sections: list[VehicleSection] = Field(default_factory=list)
    vehicle_images: list[VehicleImage] = Field(default_factory=list)
