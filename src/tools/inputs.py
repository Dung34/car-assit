"""Input model là nguồn JSON schema duy nhất gửi cho LLM."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from src.domain.documents import DocType, Language, VehicleGroup
from src.domain.structured import StrictModel


class SearchDocsInput(StrictModel):
    query: str = Field(min_length=1, max_length=2000)
    model: str | None = None
    model_year: int | None = Field(default=None, ge=2018, le=2100)
    doc_types: list[DocType] | None = Field(default=None, max_length=10)
    doc_ids: list[str] | None = Field(
        default=None, max_length=1000, description="Chỉ tìm trong các tài liệu này"
    )
    language: Language | None = None
    vehicle_group: VehicleGroup | None = None
    all_versions: bool = False
    top_k: int = Field(default=5, ge=1, le=8)


class DateContext(StrictModel):
    invoice_date: date | None = None
    deposit_date: date | None = None
    booking_date: date | None = None
    purchase_date: date | None = None


class VehicleRef(StrictModel):
    model: str = Field(
        min_length=1,
        max_length=100,
        description="Tên mẫu xe người dùng nêu hoặc lấy từ kết quả filter_vehicles, vd. 'VF 8'; "
        "tên đời như 'VF 8 All New' cũng được",
    )
    line: str | None = Field(
        default=None,
        max_length=100,
        description="Đời xe khi mẫu có nhiều đời, vd. 'VF 8 All New'. Không rõ thì bỏ trống; "
        "tool sẽ trả need_info kèm danh sách đời để hỏi lại người dùng",
    )
    version: str | None = Field(
        default=None, max_length=100, description="Phiên bản, vd. 'Eco', 'Plus'; tùy chọn"
    )


InfoGroup = Literal["prices", "colors", "promotions", "features", "specs"]
# Không có "overview": mục tổng quan của trang đại lý lẫn quảng cáo, chỉ dùng tự động khi xe
# không có mục nội/ngoại thất (vd. dòng Green).
Section = Literal["exterior", "interior", "safety", "performance"]


class VehicleInfoInput(StrictModel):
    vehicles: list[VehicleRef] = Field(
        min_length=1,
        max_length=4,
        description="Một đến bốn xe. Từ hai xe trở lên thì kết quả có thêm `comparison` do "
        "hệ thống tính",
    )
    include: list[InfoGroup] = Field(
        default_factory=lambda: ["prices"],
        min_length=1,
        description="Nhóm thông tin, chỉ chọn nhóm người dùng hỏi: prices (phiên bản, giá niêm "
        "yết), colors (màu, phụ phí), promotions (ưu đãi đang ghi nhận), features (mô tả nội/ngoại "
        "thất, an toàn, vận hành), specs (thông số trong bảng). Câu hỏi chung về một xe: prices "
        "và colors",
    )
    sections: list[Section] = Field(
        default_factory=list,
        max_length=4,
        description="Mục mô tả khi include có features; chỉ chọn mục người dùng hỏi. Bỏ trống "
        "= cả bốn mục",
    )
    attributes: list[str] = Field(
        default_factory=list, max_length=30, description="Thuộc tính thông số khi include có specs"
    )
    date_context: DateContext = DateContext()


class FilterVehiclesInput(StrictModel):
    group: str | None = Field(default=None, description="Nhóm xe, vd. SUV, MPV, MINICAR")
    budget_min_vnd: int | None = Field(default=None, ge=0, description="Giá niêm yết tối thiểu")
    budget_max_vnd: int | None = Field(default=None, gt=0, description="Giá niêm yết tối đa")
    seats_min: int | None = Field(default=None, ge=1, le=60, description="Số chỗ tối thiểu")
    range_km_min: int | None = Field(
        default=None, ge=1, description="Quãng đường mỗi lần sạc tối thiểu (km)"
    )


class PurchaseVehicle(StrictModel):
    model: str = Field(min_length=1, max_length=100, description="Tên mẫu xe người dùng nêu")
    line: str | None = Field(
        default=None, max_length=100, description="Đời xe khi mẫu có nhiều đời"
    )
    version: str | None = Field(
        default=None,
        max_length=100,
        description="Phiên bản cần tính; thiếu thì tool trả danh sách phiên bản để hỏi lại",
    )
    color_group: Literal["basic", "advanced"] | None = Field(
        default=None,
        description="Nhóm màu: basic (cơ bản) hoặc advanced (nâng cao, có phụ phí). Không rõ "
        "thì bỏ trống; tool trả need_info kèm phụ phí để hỏi lại",
    )
    date_context: DateContext = DateContext()
    policy_choice_ref: str | None = Field(
        default=None, description="ref của mức giá người dùng chọn khi tool trả nhiều lựa chọn"
    )


class OnRoadCostInput(PurchaseVehicle):
    province: str | None = Field(
        default=None,
        max_length=100,
        description="Tỉnh/thành đăng ký xe, vd. 'Hà Nội'. Thiếu thì tool trả need_info",
    )
    vehicle_class: str | None = Field(
        default=None,
        description="Chỉ truyền khi tool trả need_info vehicle_class kèm lựa chọn",
    )


class InstallmentInput(PurchaseVehicle):
    down_payment_percent: Decimal | None = Field(
        default=None, gt=0, lt=100, description="Tỷ lệ trả trước (%) trên giá xe"
    )
    down_payment_vnd: int | None = Field(default=None, gt=0, description="Số tiền trả trước")
    term_months: int | None = Field(default=None, ge=6, le=96, description="Kỳ hạn vay (tháng)")
    annual_interest_rate_percent: Decimal | None = Field(
        default=None,
        ge=0,
        le=50,
        description="Lãi suất năm (%) DO NGƯỜI DÙNG NHẬP. Không tự điền; thiếu thì hỏi lại",
    )
    method: Literal["declining_balance", "annuity"] | None = Field(
        default=None,
        description="Cách tính: declining_balance (dư nợ giảm dần, mặc định) hoặc annuity "
        "(trả đều mỗi kỳ)",
    )

    @model_validator(mode="after")
    def one_down_payment(self):
        if self.down_payment_percent is not None and self.down_payment_vnd is not None:
            raise ValueError("Chỉ truyền down_payment_percent hoặc down_payment_vnd")
        return self


class MaintenanceInput(StrictModel):
    model: str | None = Field(default=None, description="Mẫu xe")
    odometer_km: int | None = Field(
        default=None, ge=0, le=10_000_000, description="Số km xe đã đi, người dùng nêu"
    )
    months_in_use: int | None = Field(
        default=None, ge=0, le=1200, description="Số tháng đã dùng xe, người dùng nêu"
    )


LocationKind = Literal["showroom", "workshop", "charging", "battery_swap"]


class LocationInput(StrictModel):
    kinds: list[LocationKind] = Field(
        min_length=1,
        max_length=4,
        description="showroom; workshop (xưởng dịch vụ); charging (trạm sạc); battery_swap",
    )
    area: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Khu vực người dùng nêu, giữ nguyên chữ, không tự thêm tỉnh hay đổi tên: tỉnh, "
        "quận/phường, tên đường, vd. 'Cầu Giấy, Hà Nội', '455 Hoàng Quốc Việt'",
    )
    near_me: bool = Field(
        default=False, description="Người dùng hỏi gần vị trí hiện tại ('gần tôi', 'gần đây')"
    )
    vehicle_segment: str | None = Field(
        default=None,
        description="car (ô tô), escooter (xe máy điện), bus (xe buýt), theo mẫu xe được hỏi; "
        "không rõ thì bỏ trống để tool hỏi lại",
    )
    include_unavailable: bool = Field(
        default=False, description="Trạm sạc: lấy cả trạm đang ngừng, hỏng, không khả dụng"
    )
    limit: int = Field(default=5, ge=1, le=10, description="Số điểm mỗi loại")
