"""Service cho POST /agent/chat: nối retriever (kèm rerank) + figures + danh mục xe của snapshot
+ tool bảng (giá, màu, ưu đãi, mô tả xe qua ToolRuntime) vào run_agent.

Đọc snapshot đang phục vụ của API.
"""

from __future__ import annotations

import logging
import mimetypes
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError

from src.agent.loop import AgentResult, run_agent
from src.api.schemas import (
    AgentChatRequest,
    AgentChatResponse,
    FigureOut,
    IconOut,
    LocationCardOut,
    OfferedFigure,
    VehicleImageOut,
)
from src.core.config import Settings, load_agent_config
from src.core.diagnostics import describe_error
from src.core.errors import AppError
from src.core.privacy import mask_payload, mask_text
from src.domain.catalog import vehicle_names
from src.domain.figures import ICON_ID, Figure, inline_icon_path
from src.domain.ports import LLMClient, Retriever
from src.domain.tools import ToolContext
from src.generation.llm.openai_compat import make_llm
from src.generation.prompts import load_prompt
from src.tools.registry import build_registry

logger = logging.getLogger(__name__)


class NotFound(AppError):
    code = "not_found"
    status_code = 404


MAX_VEHICLE_IMAGES = 6  # Ảnh ngoại/nội thất; ảnh màu lấy đủ cho bộ chọn màu
_IMAGE_LABEL = {"exterior": "Ngoại thất", "interior": "Nội thất"}


def read_data_file(data_dir: Path, relpath: str) -> tuple[Path, str] | None:
    """File `relpath` (tương đối DATA_DIR) trên máy này kèm media type; None khi không có."""
    local = data_dir / relpath
    if not local.is_file():
        return None
    return local, mimetypes.guess_type(local.name)[0] or "application/octet-stream"


def vehicle_image_url(checksum: str) -> str:
    return f"/api/v1/vehicle-images/{checksum}"


def vehicle_images(rows: list[dict], refs: list[str], names: dict) -> list[VehicleImageOut]:
    """Ảnh theo thứ tự nguồn được trích rồi thứ tự trên trang; bỏ trùng.

    Ảnh màu: đủ màu của mỗi đời xe được trích (bộ chọn màu). Ảnh ngoại/nội thất: tối đa
    `MAX_VEHICLE_IMAGES`. `names`: (model, line_key) → tên đời xe. Chú thích chỉ nói ảnh thuộc mục
    nào, không mô tả nội dung ảnh.
    """
    order = {ref: i for i, ref in enumerate(refs)}
    out, seen, gallery = [], set(), 0
    for row in sorted(rows, key=lambda r: (order.get(r["cited_ref"], len(order)), r["seq"])):
        if row["checksum_sha256"] in seen:
            continue
        name = names.get((row["model"], row["line_key"])) or row["model"]
        if row["context"] == "color":
            advanced = row.get("color_group") == "advanced"
            caption = "Nâng cao" if advanced else "Cơ bản"
        else:
            if gallery == MAX_VEHICLE_IMAGES:
                continue
            gallery += 1
            caption = f"{_IMAGE_LABEL[row['context']]} {name}"
        seen.add(row["checksum_sha256"])
        out.append(
            VehicleImageOut(
                image_url=vehicle_image_url(row["checksum_sha256"]),
                context=row["context"],
                vehicle=name,
                caption=caption,
                color_group=row.get("color_group"),
                hex=row.get("hex"),
                surcharge_vnd=row.get("surcharge_vnd"),
                source_uri=row["source_locator"].split("#", 1)[0],
                cited_ref=row["cited_ref"],
            )
        )
    return out


MAX_LOCATION_CARDS = 20  # 4 loại × 5 điểm mặc định


def location_cards(found: Mapping[str, dict]) -> list[LocationCardOut]:
    """Thẻ địa điểm: mọi điểm find_location đã trả trong lượt, theo thứ tự tool (theo loại, gần
    trước). Thẻ là phần chính; câu trả lời chỉ tóm tắt vài điểm nên không lọc theo trích dẫn."""
    return [
        LocationCardOut.model_validate(item) for item in list(found.values())[:MAX_LOCATION_CARDS]
    ]


def figure_url(doc_id: str, figure_id: str) -> str:
    return "/api/v1/figures/image?" + urlencode({"doc_id": doc_id, "figure_id": figure_id})


def icon_url(doc_id: str, icon_id: str) -> str:
    return "/api/v1/figures/icon?" + urlencode({"doc_id": doc_id, "icon_id": icon_id})


def to_response(
    req: AgentChatRequest,
    result: AgentResult,
    *,
    debug: bool,
    images: list[VehicleImageOut] = (),
    tool_ctx=None,
    trace_id: str = "",
) -> AgentChatResponse:
    cards, needs_location, accuracy = [], False, None
    if tool_ctx is not None:
        needs_location = tool_ctx.location_requested and tool_ctx.user_location is None
        if result.answer.behavior == "answer":
            cards = location_cards(tool_ctx.locations)
            if tool_ctx.user_location is not None and cards:
                accuracy = tool_ctx.user_location_accuracy_m
    answer = result.answer.model_dump()
    answer["answer"] = mask_text(answer["answer"], keep_hotlines=True)
    answer["context"] = mask_payload(answer["context"])
    return AgentChatResponse(
        **answer,
        trace_id=trace_id,
        session_id=req.session_id,
        request_id=req.request_id,
        stop_reason=result.stop_reason,
        llm_calls=result.llm_calls,
        figures=[
            FigureOut(
                **f.model_dump(exclude={"image_path"}),
                image_url=figure_url(f.doc_id, f.figure_id),
            )
            for f in result.figures
        ],
        icons=[
            IconOut(icon_id=i.icon_id, doc_id=i.doc_id, image_url=icon_url(i.doc_id, i.icon_id))
            for i in result.icons
        ],
        figures_offered=[
            OfferedFigure(
                label=label,
                figure_id=figure_id,
                doc_id=figure_id.rsplit("#", 1)[0],
                image_url=figure_url(figure_id.rsplit("#", 1)[0], figure_id),
            )
            for label, figure_id in result.figures_offered.items()
        ],
        figures_requested=result.figures_requested,
        vehicle_images=list(images),
        locations=cards,
        needs_user_location=needs_location,
        user_location_accuracy_m=accuracy,
        steps=mask_payload([s.model_dump(exclude_defaults=True) for s in result.steps]),
        tool_outputs=result.tool_outputs if result.answer.behavior == "answer" else [],
        warnings=mask_payload(result.warnings),
        trace=mask_payload(result.trace) if debug else [],
    )


class AgentChatService:
    """`live.at(snapshot_id)`: retriever theo method + `documents` của snapshot (LiveRetrievers).
    `record_trace(trace_id, payload)`: lưu trace mọi request (bảng traces, tự mask PII).
    `tools`: ToolRuntime (registry + context snapshot); None thì không có snapshot nào (test).
    """

    def __init__(
        self,
        settings: Settings,
        live,
        rerank: Callable[[Retriever], Retriever],
        list_figures: Callable[[list[str]], list[Figure]],
        record_trace: Callable[[str, dict], None],
        tools=None,
    ) -> None:
        self._settings = settings
        self._tools = tools
        self._record_trace = record_trace
        self._live = live
        # search_docs của registry là đường tìm tài liệu duy nhất của agent
        self._registry = tools.registry if tools is not None else build_registry(live, None, rerank)
        self._list_figures = list_figures
        self._image_dir = settings.data_dir / "processed"
        self._llm: LLMClient | None = None
        self._lock = threading.Lock()
        self._figures_key: tuple[str, ...] | None = None
        self._figures: list[Figure] = []

    def _figures_for(self, documents: Mapping[str, Mapping]) -> list[Figure]:
        key = tuple(sorted(documents))
        with self._lock:
            if key != self._figures_key:
                self._figures = self._list_figures(list(key)) if key else []
                self._figures_key = key
            return self._figures

    def answer(
        self, req: AgentChatRequest, *, debug: bool = False, on_event=None
    ) -> AgentChatResponse:
        trace_id = str(uuid4())
        started = time.perf_counter()
        version = None
        partial_trace = []
        stage = "llm_setup"
        result: AgentResult | None = None
        error: Exception | None = None
        images: list[VehicleImageOut] = []
        tool_ctx: ToolContext | None = None
        try:
            if self._llm is None:
                self._llm = make_llm(self._settings)
            stage = "agent_configuration"
            config = load_agent_config(self._settings.config_path)
            version, template = load_prompt(config.prompt)
            # Mask PII trước khi câu hỏi và lịch sử đi vào LLM, trace và câu trả lời (như /chat)
            question = mask_text(req.question)
            stage = "tool_context"
            tool_ctx = self._tool_context(req, question, config.top_k)
            offer_tables = tool_ctx is not None
            if tool_ctx is None:  # Không đọc được snapshot: trả lời không có tài liệu và bảng
                tool_ctx = ToolContext(
                    trace_id=trace_id,
                    session_id=req.session_id or trace_id,
                    request_id=req.request_id or trace_id,
                    question=question,
                    top_k=config.top_k,
                )
            stage = "retriever_setup"
            # Cùng snapshot với tool bảng của request này (search_docs cũng đọc qua ctx)
            documents = self._live.at(tool_ctx.snapshot_id).documents
            tool_ctx.trace_id = trace_id
            stage = "agent_processing"
            result = run_agent(
                question,
                llm=self._llm,
                registry=self._registry,
                tool_ctx=tool_ctx,
                documents=documents,
                template=template,
                prompt_version=version,
                config=config,
                vehicle_names=vehicle_names(tool_ctx.catalog),
                figures=self._figures_for(documents),
                read_image=self._read_image,
                offer_tables=offer_tables,
                on_event=on_event,
                trace_sink=partial_trace,
            )
            stage = "response_images"
            images = self._images_for(result, tool_ctx)
        except Exception as e:
            error = e
            raise
        finally:
            snapshot_id = tool_ctx.snapshot_id if tool_ctx is not None else None
            self._save_trace(
                req, version, started, result, error, trace_id, partial_trace, stage, snapshot_id
            )
        return to_response(
            req, result, debug=debug, images=images, tool_ctx=tool_ctx, trace_id=trace_id
        )

    def _images_for(self, result: AgentResult, tool_ctx) -> list[VehicleImageOut]:
        """Ảnh theo nguồn bảng được trích (màu, ngoại/nội thất); lỗi DB thì bỏ ảnh, giữ trả lời."""
        if tool_ctx is None or tool_ctx.snapshot_id is None or result.answer.behavior != "answer":
            return []
        refs = [c.ref for c in result.answer.citations if c.kind == "table" and c.ref]
        if not refs:
            return []
        try:
            queries = self._tools.queries
            rows = queries.images_for_refs(tool_ctx.snapshot_id, refs)
            names = {
                (r["model"], r["line_key"]): r["line_name"]
                for r in queries.lines(tool_ctx.snapshot_id)
            }
        except SQLAlchemyError:
            logger.exception("không đọc được ảnh xe; trả lời không kèm ảnh")
            return []
        return vehicle_images(rows, refs, names)

    def vehicle_image(self, checksum: str) -> tuple[Path, str]:
        """(file, content type) của ảnh thuộc snapshot đang dùng; ngoài DATA_DIR/raw thì 404."""
        snapshot = self._tools.queries.snapshot() if self._tools is not None else None
        row = self._tools.queries.image(snapshot["snapshot_id"], checksum) if snapshot else None
        if row is None:
            raise NotFound(f"Không có ảnh {checksum}")
        root = (self._settings.data_dir / "raw").resolve()
        path = (self._settings.data_dir / row["local_path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise NotFound(f"Thiếu file ảnh {checksum}")
        return path, row["content_type"]

    def _tool_context(self, req: AgentChatRequest, question: str, top_k: int):
        """Context của snapshot active, không nạp chunk. DB lỗi thì trả None (không có snapshot)."""
        if self._tools is None:
            return None
        try:
            ctx = self._tools.context(
                question=question,
                session_id=req.session_id,
                request_id=req.request_id,
                top_k=top_k,
            )
        except SQLAlchemyError:
            logger.exception("không đọc được snapshot; /agent/chat trả lời không có dữ liệu")
            return None
        if req.user_location is not None:
            ctx.user_location = (req.user_location.lat, req.user_location.lng)
            ctx.user_location_accuracy_m = req.user_location.accuracy_m
        return ctx

    def _save_trace(
        self,
        req,
        version,
        started,
        result,
        error,
        trace_id: str,
        partial_trace=None,
        stage=None,
        snapshot_id=None,
    ) -> None:
        """Ghi trace cả khi lỗi; lỗi ghi trace chỉ log, không làm hỏng câu trả lời."""
        payload = {
            "endpoint": "/agent/chat",
            "traffic_type": req.traffic_type,
            "request_id": req.request_id,
            "session_id": req.session_id,
            "snapshot_id": snapshot_id,
            "prompt_version": version,
            "question": req.question,  # record_trace mask PII trước khi lưu
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
        if result is not None and error is None:
            usage = result.answer.usage
            payload.update(
                status="ok",
                stop_reason=result.stop_reason,
                behavior=result.answer.behavior,
                llm_calls=result.llm_calls,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                answer=result.answer.answer,
                steps=result.trace,
            )
        else:
            steps = list(partial_trace or (result.trace if result else []))
            failed = steps[-1] if steps and steps[-1].get("error_details") else None
            if failed is None:
                details = describe_error(error, stage or "unknown")
                failed = {
                    "type": "operation",
                    "status": "error",
                    "stage": details["stage"],
                    "error": details["message"],
                    "error_details": details,
                }
                steps.append(failed)
            details = dict(failed["error_details"])
            details["step_index"] = len(steps) - 1
            # Model is config metadata; redact any configured credential accidentally put there.
            model = getattr(self._settings, "llm_model", "")
            for name in ("llm_api_key", "openrouter_api_key"):
                secret = getattr(self._settings, name, None)
                if secret and secret.get_secret_value():
                    value = secret.get_secret_value()
                    values = [value] + [part.partition("=")[2] for part in value.split(",")]
                    for value in values:
                        if value:
                            model = model.replace(value, "<REDACTED>")
            provider = getattr(self._settings, "llm_provider", "unknown")
            if failed.get("type") == "llm" or details.get("stage") == "llm_setup":
                details.update(
                    model=mask_text(model[:160]),
                    provider=provider
                    if provider in ("openai", "openrouter", "gemini")
                    else "unknown",
                )
            failed["error_details"] = details
            llm_steps = [s for s in steps if s.get("type") == "llm"]
            observed = [s for s in llm_steps if s.get("status") != "error"]
            payload.update(
                status="error",
                error=type(error).__name__,
                error_details=details,
                steps=[{**s, "i": i} for i, s in enumerate(steps)],
                llm_calls=len(llm_steps) if llm_steps else None,
                input_tokens=sum(s.get("input_tokens", 0) for s in observed) if observed else None,
                output_tokens=sum(s.get("output_tokens", 0) for s in observed)
                if observed
                else None,
                usage_complete=False,
            )
        try:
            self._record_trace(trace_id, mask_payload(payload))
        except Exception:
            logger.exception("không ghi được trace /agent/chat %s", req.request_id)

    def _read_image(self, image_path: str) -> tuple[bytes, str] | None:
        """Ảnh hình (đường dẫn tương đối processed/) để gửi kèm LLM."""
        found = read_data_file(self._settings.data_dir, f"processed/{image_path}")
        if found is None:
            return None
        path, media_type = found
        return path.read_bytes(), media_type

    def icon_image(self, doc_id: str, icon_id: str) -> tuple[Path, str]:
        if doc_id not in self._live.active().documents or not ICON_ID.fullmatch(icon_id):
            raise NotFound(f"Không có icon {doc_id}/{icon_id}")
        found = read_data_file(
            self._settings.data_dir, f"processed/{inline_icon_path(doc_id, icon_id)}"
        )
        if found is None:
            raise NotFound(f"Thiếu file ảnh của icon {icon_id}")
        return found

    def figure_image(self, doc_id: str, figure_id: str) -> tuple[Path, str]:
        figure = next(
            (
                f
                for f in self._figures_for(self._live.active().documents)
                if f.doc_id == doc_id and f.figure_id == figure_id
            ),
            None,
        )
        if figure is None:
            raise NotFound(f"Không có hình {doc_id}/{figure_id}")
        path = (self._image_dir / figure.image_path).resolve()
        if not path.is_relative_to(self._image_dir.resolve()):
            raise NotFound(f"Thiếu file ảnh của hình {figure_id}")
        relpath = str(path.relative_to(self._settings.data_dir.resolve()))
        found = read_data_file(self._settings.data_dir, relpath)
        if found is None:
            raise NotFound(f"Thiếu file ảnh của hình {figure_id}")
        return found
