"""Allowlist cố định; Pydantic validate tại biên trước dispatch.

Agent chọn tool đưa cho LLM qua `TABLE_TOOLS` (src/agent/loop.py).
"""

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from src.core.errors import AppError
from src.domain.tools import ToolError, ToolFailure, ToolResult, tool_parameters
from src.tools.inputs import (
    FilterVehiclesInput,
    InstallmentInput,
    LocationInput,
    MaintenanceInput,
    OnRoadCostInput,
    SearchDocsInput,
    VehicleInfoInput,
)
from src.tools.locations import FindLocation
from src.tools.ownership import maintenance_schedule
from src.tools.purchase import estimate_installment, estimate_on_road_cost
from src.tools.search_docs import SearchDocs
from src.tools.vehicle_info import filter_vehicles, get_vehicle_info


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    input_model: type[BaseModel]
    run: Callable

    def schema(self):
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": tool_parameters(self.input_model),
            },
        }


class ToolRegistry:
    def __init__(self, definitions):
        self.tools = {tool.name: tool for tool in definitions}
        if len(self.tools) != len(definitions):
            raise ValueError("Trùng tên tool")

    def schemas(self):
        return [tool.schema() for tool in self.tools.values()]

    def call(self, name, arguments, ctx) -> ToolResult | ToolError:
        try:
            ctx.remaining()
            tool = self.tools.get(name)
            if tool is None:
                raise ToolFailure("invalid_input", "Tool không có trong allowlist")
            if isinstance(arguments, str) and len(arguments.encode()) > 24000:
                raise ToolFailure("invalid_input", "Tool arguments quá dài")
            args = (
                tool.input_model.model_validate_json(arguments)
                if isinstance(arguments, str)
                else tool.input_model.model_validate(arguments)
            )
            result = tool.run(args, ctx)
            ctx.remaining()
            return result
        except ValidationError as exc:
            fields = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
            return ToolError(
                code="invalid_input", message="Input không hợp lệ: " + ", ".join(fields)
            )
        except ToolFailure as exc:
            return exc.error
        except AppError:
            return ToolError(
                code="internal",
                message="Dịch vụ truy xuất thất bại; kiểm tra cấu hình và log máy chủ",
            )
        except (SQLAlchemyError, ValueError, OSError):
            return ToolError(
                code="internal", message="Tool thất bại; kiểm tra dữ liệu và log máy chủ"
            )


def build_registry(live, store, rerank=None) -> ToolRegistry:
    """`live`: retriever đang phục vụ (`LiveRetrievers`) cho search_docs;
    `store` cho find_location."""
    return ToolRegistry(
        [
            ToolDefinition(
                "search_docs",
                "Tìm đoạn gốc trong hướng dẫn sử dụng, sổ bảo hành, chính sách; không tính số.",
                SearchDocsInput,
                SearchDocs(live, rerank).run,
            ),
            ToolDefinition(
                "get_vehicle_info",
                "Tra 1–4 xe theo mẫu/đời/phiên bản: giá niêm yết, màu và phụ phí, ưu đãi, mô tả "
                "nội/ngoại thất, thông số (chọn bằng include). Từ hai xe trở lên trả thêm phần so "
                "sánh do hệ thống tính.",
                VehicleInfoInput,
                get_vehicle_info,
            ),
            ToolDefinition(
                "filter_vehicles",
                "Lọc mẫu xe theo nhóm và khoảng giá niêm yết; không xác nhận xe đang bán.",
                FilterVehiclesInput,
                filter_vehicles,
            ),
            ToolDefinition(
                "estimate_on_road_cost",
                "Ước tính chi phí lăn bánh một phiên bản: giá + phụ phí màu + các khoản phí có "
                "nguồn; liệt kê khoản chưa có nguồn. Không trừ ưu đãi.",
                OnRoadCostInput,
                estimate_on_road_cost,
            ),
            ToolDefinition(
                "estimate_installment",
                "Tính lịch trả góp một phiên bản theo trả trước, kỳ hạn và lãi suất người dùng "
                "nhập. Không tư vấn vay.",
                InstallmentInput,
                estimate_installment,
            ),
            ToolDefinition(
                "find_location",
                "Tìm showroom/xưởng/trạm theo loại xe, địa chỉ hoặc tọa độ. Gọi một lần với mọi "
                "loại người dùng hỏi trong kinds.",
                LocationInput,
                FindLocation(store).run,
            ),
            ToolDefinition(
                "maintenance_schedule",
                "Lịch bảo dưỡng chính thức của một mẫu. Có km hoặc tháng: mốc kế tiếp và hạng mục "
                "kiểm tra/thay thế ở mốc đó, mốc vừa tới, chu kỳ riêng. Bỏ trống cả hai: tóm tắt "
                "mọi mốc kèm hạng mục thay thế.",
                MaintenanceInput,
                maintenance_schedule,
            ),
        ]
    )
