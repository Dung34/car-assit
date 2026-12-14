"""Agent RAG cho UI: POST /agent/chat (run_agent, prompt `agent.prompt`), ảnh hình và ảnh xe."""

from __future__ import annotations

import json
import logging
import queue
import threading
from collections.abc import Iterator

from fastapi import APIRouter, Path
from fastapi.responses import FileResponse, StreamingResponse

from src.api.deps import Svc
from src.api.schemas import AgentChatRequest, AgentChatResponse

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/agent/chat", response_model=AgentChatResponse)
def agent_chat(req: AgentChatRequest, svc: Svc, debug: bool = False) -> AgentChatResponse:
    return svc.agent.answer(req, debug=debug)


def _sse(kind: str, data: dict) -> str:
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/agent/chat/stream")
def agent_chat_stream(req: AgentChatRequest, svc: Svc, debug: bool = False) -> StreamingResponse:
    """SSE chỉ mang tiến trình (`status`), không stream từng chữ: câu trả lời còn qua bước
    ghép citation.
    Event cuối `final` là đúng JSON của /agent/chat; lỗi thì `error`. Agent chạy ở thread riêng
    nên client ngắt giữa chừng thì request vẫn chạy xong và ghi trace đúng một lần."""
    return stream_answer(
        lambda emit: svc.agent.answer(req, debug=debug, on_event=emit), req.request_id
    )


def stream_answer(answer, request_id):
    events: queue.Queue[dict] = queue.Queue()

    def work() -> None:
        try:
            response = answer(events.put)
            events.put({"type": "final", "response": response.model_dump(mode="json")})
        except Exception:
            logger.exception("/agent/chat/stream lỗi %s", request_id)
            events.put({"type": "error"})

    def stream() -> Iterator[str]:
        threading.Thread(target=work, daemon=True).start()
        yield _sse("status", {"status": "started", "label": "Đã nhận câu hỏi"})
        while True:
            event = events.get()
            if event["type"] == "final":
                yield _sse("final", event["response"])
                return
            if event["type"] == "error":
                yield _sse("error", {"message": "Không tạo được câu trả lời, vui lòng thử lại"})
                return
            yield _sse("status", event)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/figures/image")  # Query param: figure_id có thể chứa "#" hoặc "/"
def figure_image(doc_id: str, figure_id: str, svc: Svc) -> FileResponse:
    content, media_type = svc.agent.figure_image(doc_id, figure_id)
    return FileResponse(content, media_type=media_type)


@router.get("/figures/icon")
def icon_image(doc_id: str, icon_id: str, svc: Svc) -> FileResponse:
    content, media_type = svc.agent.icon_image(doc_id, icon_id)
    return FileResponse(content, media_type=media_type)


@router.get("/vehicle-images/{checksum}")
def vehicle_image(svc: Svc, checksum: str = Path(pattern=r"^[0-9a-f]{64}$")) -> FileResponse:
    path, content_type = svc.agent.vehicle_image(checksum)
    # Ảnh bất biến theo checksum: cho trình duyệt cache lâu.
    return FileResponse(
        path, media_type=content_type, headers={"Cache-Control": "public, max-age=86400"}
    )
