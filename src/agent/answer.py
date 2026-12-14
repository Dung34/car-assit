"""Kết quả cuối của agent: schema `final_answer`, đọc JSON, câu trả lời lăn bánh do code viết."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

from src.agent.figures import FigureRef
from src.domain.citations import Behavior
from src.domain.tools import ToolResult, tool_parameters
from src.generation.citation import MARKER


# Input của `final_answer`: kết quả cuối dạng JSON, kết thúc loop. Không dùng docstring vì
# Pydantic đưa docstring vào schema gửi LLM.
class FinalAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    behavior: Behavior = Field(
        description="answer: trả lời có bằng chứng. clarify: hỏi lại thông tin còn thiếu, thường "
        "là mẫu xe. abstain: đã tìm mà tài liệu không có, câu hỏi ngoài phạm vi, hoặc mẫu xe "
        "chưa có tài liệu."
    )
    answer: str = Field(
        min_length=1,
        description="Nội dung cho người dùng (Markdown, tiếng Việt). answer: mỗi phát biểu kèm "
        "marker [n] trong kết quả tool (đoạn của search_docs hoặc nguồn của tool bảng). clarify: "
        "câu hỏi lại. abstain: nói rõ thiếu gì; phần đã tìm thấy vẫn kèm [n].",
    )
    figures: list[FigureRef] = Field(
        default_factory=list,
        description="Hình và số chú thích có tên đúng thứ người dùng hỏi (thường với câu hỏi ở "
        "đâu, nút nào, trông thế nào), chỉ lấy từ <figures> của search_docs; hình không có số "
        "phù hợp mà ảnh thể hiện rõ thứ được hỏi thì chọn cả hình, bỏ trống callout; có thể "
        "rỗng. Không viết 'Xem số … trên hình …' vào answer: hệ thống tự thêm.",
    )


FINAL_ANSWER_TOOL = {
    "type": "function",
    "function": {
        "name": "final_answer",
        "description": "Gửi kết quả cuối cho người dùng và kết thúc. Gọi đúng một lần, khi đã đủ "
        "bằng chứng, cần hỏi lại, hoặc đã tìm mà không có.",
        "parameters": tool_parameters(FinalAnswer),
    },
}


FORCE_FINAL = {"type": "function", "function": {"name": "final_answer"}}


_ROAD_COST_QUESTIONS = {
    "province": "Bạn đăng ký xe ở tỉnh hoặc thành phố nào?",
    "vehicle.version": "Bạn muốn tính cho phiên bản xe nào?",
    "vehicle.color_group": "Bạn chọn nhóm màu cơ bản hay nâng cao?",
}


_ROAD_FEE_LABELS = {
    "registration_tax": "lệ phí trước bạ",
    "plate_fee": "lệ phí cấp biển số",
    "road_maintenance_fee_1y": "phí sử dụng đường bộ năm đầu",
    "compulsory_insurance_1y": "bảo hiểm trách nhiệm dân sự bắt buộc",
    "inspection_fee": "giá dịch vụ đăng kiểm",
    "inspection_certificate_fee": "lệ phí cấp giấy chứng nhận kiểm định",
    "vat": "VAT",
}


def strip_fence(text: str) -> str:
    """Bỏ khối ```json … ``` bao quanh JSON nếu có."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.removesuffix("```").strip()
    return text


def retain_other_citations(answer: str, road_markers: set[int]) -> list[str]:
    """Giữ cụm văn bản đến marker kế tiếp để giữ cả câu dẫn và tiêu đề của phần có nguồn."""
    retained = []
    pending = []
    # parse_answer đã chuẩn hóa nhóm trích dẫn thành từng marker [n].
    for segment in re.split(r"(?<=[.!?])(?=\s)|(?=\n)", answer):
        pending.append(segment)
        cited = {int(match[2]) for match in MARKER.finditer(segment)}
        if cited:
            if cited.isdisjoint(road_markers):
                retained.append("".join(pending).strip())
            pending.clear()
    return retained


def road_cost_answer(
    estimate: ToolResult,
    markers: dict[str, int],
    behavior: Behavior,
    *,
    include_complete: bool = False,
) -> tuple[Behavior, str] | None:
    if estimate.status == "need_info" and behavior != "clarify":
        missing = estimate.missing_fields
        if missing and all(field in _ROAD_COST_QUESTIONS for field in missing):
            return "clarify", " ".join(_ROAD_COST_QUESTIONS[field] for field in missing)
    complete = estimate.result.get("complete")
    if estimate.status != "ok" or (
        complete is not False and not (include_complete and complete is True)
    ):
        return None

    total = estimate.result.get("total_known_vnd")
    refs = "".join(f"[{markers[source.ref]}]" for source in estimate.sources)
    if type(total) is not int or not refs:
        return "abstain", "Chưa đủ dữ liệu có nguồn để báo chi phí lăn bánh."
    amount = f"{total:,}".replace(",", ".")
    if complete:
        return "answer", f"**Tổng chi phí lăn bánh: {amount} đồng** {refs}."
    missing_names = [
        _ROAD_FEE_LABELS.get(item, "khoản phí chưa xác định")
        for item in estimate.result.get("not_included", [])
    ]
    missing = f" Chưa tính: {', '.join(dict.fromkeys(missing_names))}." if missing_names else ""
    return (
        "answer",
        f"**Tổng tạm tính: {amount} đồng** {refs}. "
        f"Đây chưa phải chi phí lăn bánh đầy đủ.{missing}",
    )


def partial_road_cost(
    answer: str, estimates: list[ToolResult], markers: dict[str, int]
) -> tuple[Behavior, str]:
    """Câu trả lời gộp có dự toán chưa đủ: code viết lại phần dự toán, giữ câu có nguồn khác."""
    road_markers = {markers[source.ref] for estimate in estimates for source in estimate.sources}
    retained = retain_other_citations(answer, road_markers)
    summaries = []
    for index, estimate in enumerate(estimates, 1):
        summary = road_cost_answer(estimate, markers, "answer", include_complete=True)
        if summary:
            _, summary_text = summary
            if len(estimates) > 1:
                vehicle = estimate.result.get("vehicle") or {}
                version = vehicle.get("version_name") or f"Dự toán {index}"
                summary_text = f"{version}: {summary_text}"
            summaries.append(summary_text)
    behavior: Behavior = "answer" if retained or MARKER.search(" ".join(summaries)) else "abstain"
    return behavior, "\n\n".join([*summaries, *retained])
