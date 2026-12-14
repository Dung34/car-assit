"""Nội dung gửi LLM: schema `search_docs`, câu nhắc, định dạng kết quả tool và nguồn cho trace."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from src.domain.documents import DocType, RetrievedChunk
from src.domain.tools import ToolResult, ToolSource, tool_parameters
from src.domain.versions import version_label
from src.generation.prompts import format_pages

# Nhãn tiến trình cho /agent/chat/stream
TOOL_LABELS = {
    "search_docs": "Đang tìm trong tài liệu",
    "get_vehicle_info": "Đang tra thông tin xe",
    "filter_vehicles": "Đang lọc xe theo nhu cầu",
    "estimate_on_road_cost": "Đang tính chi phí lăn bánh",
    "estimate_installment": "Đang tính trả góp",
    "find_location": "Đang tìm địa điểm",
    "maintenance_schedule": "Đang tra lịch bảo dưỡng",
}


_SECTION = re.compile(r"^# @([a-z_]+)[ \t]*\n", re.MULTILINE)
# Mục chỉ gửi khi điều kiện đúng (AgentPrompt.system); mục tên tool gửi khi có tool đó
_CONDITIONAL = {"tables", "safety", "other_brand", "many_models", *TOOL_LABELS}
_REQUIRED = {"footer", "final_note", "figure_images"}


@dataclass(frozen=True)
class AgentPrompt:
    """Prompt agent (configs/prompts/agent.vN.md): phần đầu luôn gửi, rồi các mục `# @tên`."""

    base: str
    sections: dict[str, str]

    @classmethod
    def parse(cls, template: str) -> AgentPrompt:
        base, *rest = _SECTION.split(template)
        sections = {name: text.strip() for name, text in zip(rest[::2], rest[1::2], strict=True)}
        if missing := _REQUIRED - sections.keys():
            raise ValueError(f"prompt thiếu mục: {sorted(missing)}")
        if unknown := sections.keys() - _REQUIRED - _CONDITIONAL:
            raise ValueError(f"prompt có mục không dùng: {sorted(unknown)}")
        return cls(base.strip(), sections)

    def system(
        self, *, user_models: list[str], today: str, branch: str, table_names: set[str]
    ) -> dict[str, str]:
        """System message: phần chung, mục đúng điều kiện, cuối cùng `footer` (phần đổi theo
        request để cuối, phần trước dùng chung được prompt cache)."""
        wanted = {
            branch,
            *table_names,
            *(["tables"] if table_names else []),
            *(["many_models"] if len(user_models) > 1 else []),
        }
        parts = [self.base, *(t for n, t in self.sections.items() if n in wanted & _CONDITIONAL)]
        content = "\n\n".join([*parts, self.sections["footer"]])
        return {
            "role": "system",
            # replace thay vì format: prompt có ví dụ JSON chứa dấu ngoặc nhọn
            "content": content.replace("{user_vehicles}", ", ".join(user_models) or "chưa nêu")
            # Cùng ngày tool dùng để tra giá; LLM không tự đoán ngày
            .replace("{today}", today),
        }


# Mô tả từng loại tài liệu cho LLM; schema chỉ liệt kê các loại có trong snapshot
DOC_TYPE_HINTS: dict[str, str] = {
    "manual": "hướng dẫn sử dụng của từng xe, gồm cả bảng thông số kỹ thuật và lịch bảo dưỡng",
    "warranty_policy": "sổ bảo hành của từng xe và chính sách bảo hành chung",
    "service_policy": "dịch vụ bảo dưỡng, sửa chữa, cứu hộ dùng chung cho mọi ô tô",
    "sales_policy": "chính sách bán hàng, ưu đãi",
    "price_list": "bảng giá",
    "spec_sheet": "brochure thông số kỹ thuật",
    "maintenance_schedule": "lịch bảo dưỡng dạng bảng riêng",
    "faq": "câu hỏi thường gặp",
}


# Input của `search_docs`; JSON schema gửi cho LLM sinh từ chính model này (không dùng docstring vì
# Pydantic đưa docstring vào schema).
class SearchDocsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, description="Câu truy vấn đã viết lại bằng thuật ngữ tài liệu")
    model: str | None = Field(
        default=None,
        description="Chỉ dùng khi người dùng nêu nhiều mẫu xe: một trong các mẫu đó. "
        "Một mẫu thì hệ thống tự lọc; chưa nêu mẫu thì chỉ tìm tài liệu dùng chung.",
    )
    model_year: int | None = Field(
        default=None,
        ge=2018,
        le=2100,
        description="Đời xe, chỉ khi người dùng nêu hoặc ngụ ý rõ đời xe của họ. Bỏ trống thì "
        "dùng tài liệu mới nhất; đời người dùng ghi rõ (vd. 'VF 8 2022') hệ thống tự lọc.",
    )
    include_old_versions: bool = Field(
        default=False,
        description="True khi người dùng hỏi về bản/quy định cũ hoặc hỏi thay đổi so với trước: "
        "kết quả gồm cả bản đã bị thay, mỗi đoạn ghi nhãn bản.",
    )
    doc_types: list[DocType] | None = Field(
        default=None,
        description="Chỉ truyền khi chắc chắn thông tin nằm ở loại tài liệu đó; bỏ trống để tìm "
        "mọi loại (khuyến nghị).",
    )


def search_docs_tool(doc_types: list[str]) -> dict[str, Any]:
    """Schema của `search_docs`; enum `doc_types` chỉ gồm các loại có trong snapshot."""
    schema = tool_parameters(SearchDocsArgs)
    schema["$defs"]["DocType"]["enum"] = doc_types
    hints = "; ".join(f"{t}: {DOC_TYPE_HINTS.get(t, t)}" for t in doc_types)
    schema["properties"]["doc_types"]["description"] += f" Các loại: {hints}."
    return {
        "type": "function",
        "function": {
            "name": "search_docs",
            "description": "Tìm đoạn tài liệu VinFast liên quan tới query, đã lọc theo mẫu xe "
            "người dùng nêu. Trả về <tool_result> gồm các đoạn '[n] (doc_id, trang hoặc mục)' "
            "kèm nội dung; [n] giữ nguyên qua mọi lần tìm, dùng đúng số đó để trích dẫn. Lỗi là "
            "một dòng 'Lỗi: …' (vd. mẫu xe chưa có tài liệu, truy vấn đã tìm): sửa lần gọi sau "
            "hoặc kết thúc.",
            "parameters": schema,
        },
    }


def compact(value: Any) -> Any:
    """Bỏ trường None và chuỗi rỗng (đệ quy) cho gọn payload LLM; giữ list, số 0, False."""
    if isinstance(value, dict):
        return {k: compact(v) for k, v in value.items() if v is not None and v != ""}
    if isinstance(value, list):
        return [compact(v) for v in value]
    return value


def format_table(name: str, result: ToolResult, source_markers: dict[str, int]) -> str:
    """Kết quả tool bảng bọc `<tool_result>`: dòng [n] cho từng nguồn, rồi JSON kết quả.

    Mỗi mục trong JSON có `ref`; `source_markers` ánh xạ ref → [n] để trích dẫn. Trường rỗng bị
    bỏ (`compact`) để giảm token.
    """
    by_ref = {s.ref: s for s in result.sources}
    lines = [
        f"[{n}] ({by_ref[ref].title}; {by_ref[ref].locator})" for ref, n in source_markers.items()
    ]
    body = json.dumps(
        {
            "status": result.status,
            "result": compact(result.model_dump(mode="json")["result"]),
            "missing_fields": result.missing_fields,
            "warnings": result.warnings,
            "source_markers": source_markers,
        },
        ensure_ascii=False,
    )
    text = "\n".join([*lines, body]).replace("</tool_result>", "&lt;/tool_result&gt;")
    return f'<tool_result name="{name}" trust="data">\n{text}\n</tool_result>'


def format_result(
    numbered: list[tuple[int, RetrievedChunk]], documents: Mapping[str, Mapping[str, Any]]
) -> str:
    """Kết quả tool bọc `<tool_result>` (docs/AGENT.md mục 7), thẻ đóng trong text bị escape.

    Đoạn của tài liệu có phiên bản ghi nhãn bản và ngày, để LLM so bản cũ với bản mới.
    """
    if not numbered:
        body = "Không tìm thấy đoạn nào."
    else:
        blocks = []
        for n, hit in numbered:
            c = hit.chunk
            where = [c.doc_id]
            if label := version_label(c.doc_id, documents.get(c.doc_id, {})):
                where.append(label)
            if c.page_start is not None:
                where.append(format_pages(c.page_start, c.page_end))
            if c.section_path:
                where.append(" > ".join(c.section_path))
            text = c.text.replace("</tool_result>", "&lt;/tool_result&gt;")
            blocks.append(f"[{n}] ({', '.join(where)})\n{text}")
        body = "\n\n".join(blocks)
    return f'<tool_result name="search_docs" trust="data">\n{body}\n</tool_result>'


def number_hits(
    hits: list[RetrievedChunk],
    evidence: list[RetrievedChunk | ToolSource],
    markers: dict[str, int],
) -> list[tuple[int, RetrievedChunk]]:
    """Gán marker [n] (chunk mới nối vào evidence; chunk đã có giữ số cũ)."""
    numbered = []
    for hit in hits:
        if hit.chunk.chunk_id not in markers:
            evidence.append(hit)
            markers[hit.chunk.chunk_id] = len(evidence)
        numbered.append((markers[hit.chunk.chunk_id], hit))
    return numbered


def trace_hits(numbered: list[tuple[int, RetrievedChunk]]) -> list[dict[str, Any]]:
    """Nguồn của một lần tìm cho trace: không lưu toàn văn chunk (docs/AGENT.md mục 7)."""
    return [
        {
            "marker": n,
            "chunk_id": hit.chunk.chunk_id,
            "page": hit.chunk.page_start,
            "score": round(hit.score, 4),
        }
        for n, hit in numbered
    ]
