"""CLI: hỏi agent (cùng service với POST /api/v1/agent/chat), in câu trả lời, nguồn và tool đã gọi.

Chạy từ thư mục gốc repo sau khi có snapshot active (scripts.tool_data sync):
    python -m scripts.ask_agent "Giá VF 3 bao nhiêu và lăn bánh ở Hà Nội hết bao nhiêu?"
    python -m scripts.ask_agent "..." --debug     # in thêm trace từng bước
Không lưu lịch sử: mỗi lần chạy là một hội thoại mới.
"""

from __future__ import annotations

import argparse
import json
import sys

from sqlalchemy.exc import SQLAlchemyError

from src.api.real import build_real
from src.api.schemas import AgentChatRequest
from src.core.config import get_settings
from src.core.errors import AppError
from src.generation.prompts import format_pages


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("question")
    parser.add_argument("--debug", action="store_true", help="In trace từng bước")
    args = parser.parse_args(argv)
    try:
        _, agent = build_real(get_settings())
        response = agent.answer(AgentChatRequest(question=args.question), debug=args.debug)
    except AppError as exc:
        print(f"{exc}", file=sys.stderr)
        return 1
    except SQLAlchemyError:
        # Lỗi driver có thể chứa credentials; chỉ in thông báo ngắn như scripts.ingest
        print("Thao tác DB lỗi; kiểm tra kết nối và đã chạy alembic upgrade head", file=sys.stderr)
        return 1

    print(f"[{response.behavior}] {response.stop_reason} · {response.llm_calls} lượt LLM\n")
    print(response.answer)
    if response.citations:
        print("\nNguồn:")
        for c in response.citations:
            where = (
                format_pages(c.page_start, c.page_end)
                if c.page_start is not None
                else " > ".join(c.section_path)
            )
            print(f"  [{c.marker}] {c.title} · {where} · {c.source_uri}")
    for step in response.steps:
        print(f"\ntool: {json.dumps(step, ensure_ascii=False)[:300]}")
    for warning in response.warnings:
        print(f"\ncảnh báo: {warning}")
    if args.debug:
        print("\ntrace:\n" + json.dumps(response.trace, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
