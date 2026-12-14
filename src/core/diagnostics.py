"""Safe, structured error evidence. Never serialize exception bodies, prompts or headers."""

import re
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

from src.core.errors import AppError

_REASONS = (
    (
        "request path cannot be relayed",
        "request_path_not_relayed",
        "Request path cannot be relayed",
        "Provider không chuyển tiếp được đường dẫn API. Kiểm tra provider và base URL.",
    ),
    (
        "context_length_exceeded",
        "context_length_exceeded",
        "Context length exceeded",
        "Ngữ cảnh vượt giới hạn model; kiểm tra số token và giới hạn ngữ cảnh.",
    ),
    (
        "maximum context length",
        "context_length_exceeded",
        "Maximum context length exceeded",
        "Ngữ cảnh vượt giới hạn model; kiểm tra số token và giới hạn ngữ cảnh.",
    ),
    (
        "insufficient_quota",
        "insufficient_quota",
        "Insufficient quota",
        "Tài khoản provider không đủ quota; kiểm tra hạn mức và thanh toán.",
    ),
    (
        "insufficient credits",
        "insufficient_quota",
        "Insufficient credits",
        "Tài khoản provider không đủ số dư.",
    ),
    (
        "model_not_found",
        "model_not_found",
        "Model not found",
        "Provider không tìm thấy model đã cấu hình.",
    ),
    (
        "no endpoints found",
        "model_not_found",
        "No endpoints found",
        "Provider không tìm thấy endpoint phù hợp với model hoặc tham số yêu cầu.",
    ),
    (
        "content_filter",
        "content_filter",
        "Content filter",
        "Provider chặn nội dung theo bộ lọc của model.",
    ),
    (
        "max_tokens=",
        "output_limit",
        "Output token limit reached",
        "Kết quả bị cắt vì chạm giới hạn token đầu ra.",
    ),
    (
        "llm trả nội dung rỗng",
        "empty_response",
        "Empty LLM response",
        "Provider không trả nội dung sử dụng được.",
    ),
)
_HTTP = {
    400: ("invalid_request", "Provider từ chối yêu cầu không hợp lệ; kiểm tra model và tham số."),
    401: ("authentication", "Provider từ chối xác thực; kiểm tra API key được cấu hình."),
    402: ("payment_required", "Provider yêu cầu thanh toán hoặc bổ sung số dư."),
    403: ("permission_denied", "Provider từ chối quyền truy cập model hoặc tài nguyên."),
    404: ("not_found", "Không tìm thấy endpoint hoặc model tại provider."),
    408: ("timeout", "Provider hết thời gian chờ xử lý."),
    429: ("rate_limit", "Provider giới hạn tốc độ hoặc quota; kiểm tra hạn mức."),
}


def describe_error(error, stage):
    """Known messages are emitted as constants; unrecognized free text stays in server logs."""
    chain, seen = [], set()
    current = error
    while current is not None and id(current) not in seen and len(chain) < 8:
        chain.append(current)
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    status = next(
        (
            e.status_code
            for e in reversed(chain)
            if not isinstance(e, AppError)
            and type(getattr(e, "status_code", None)) is int
            and 100 <= e.status_code <= 599
        ),
        None,
    )
    names = [type(e).__name__ for e in chain]
    code, message = "internal_error", "Lỗi nội bộ; đối chiếu vị trí mã nguồn và log backend."
    provider_message = None
    if status:
        code, message = _HTTP.get(
            status,
            (
                "provider_unavailable" if status >= 500 else "provider_error",
                "Provider trả lỗi máy chủ." if status >= 500 else "Provider trả lỗi HTTP.",
            ),
        )
    if any("Timeout" in name for name in names):
        code, message = "timeout", "Hết thời gian chờ phản hồi từ dịch vụ."
    elif any("Connection" in name for name in names):
        code, message = "connection_error", "Không kết nối được dịch vụ; kiểm tra mạng và endpoint."
    elif names and names[0] == "LLMError" and status is None:
        code, message = "llm_error", "LLM không hoàn thành yêu cầu; chưa có mã HTTP từ provider."
    for exc in reversed(chain):
        text = str(exc)[:4000].lower()
        match = next((reason for reason in _REASONS if reason[0] in text), None)
        if match:
            _, code, provider_message, message = match
            break
        if "cần llm_api_key" in text or "cần llm_model" in text or "llm_provider phải" in text:
            code, message = (
                "llm_configuration",
                "Thiếu hoặc sai cấu hình LLM_PROVIDER/LLM_MODEL/LLM_API_KEY.",
            )
    sqlstate = next(
        (
            getattr(e, "sqlstate", None)
            for e in reversed(chain)
            if re.fullmatch(r"[0-9A-Z]{5}", str(getattr(e, "sqlstate", "")))
        ),
        None,
    )
    if sqlstate:
        code = "database_error"
        message = {
            "42P01": "Database thiếu bảng cần sử dụng.",
            "42703": "Database thiếu cột mà truy vấn yêu cầu.",
            "57014": "Truy vấn database bị hủy hoặc vượt thời gian chờ.",
        }.get(sqlstate, "Database trả lỗi; đối chiếu SQLSTATE và migration.")
    frames = []
    for frame in traceback.extract_tb(error.__traceback__)[-12:]:
        path = Path(frame.filename)
        if "src" in path.parts:
            filename = "/".join(path.parts[path.parts.index("src") :])
            frames.append({"file": filename, "line": frame.lineno, "function": frame.name})
    return {
        "type": type(error).__name__,
        "cause_type": names[-1] if names else None,
        "stage": stage,
        "code": code,
        "message": message,
        "provider_message": provider_message,
        "http_status": status,
        "sqlstate": sqlstate,
        "retryable": code in ("timeout", "connection_error", "rate_limit", "provider_unavailable"),
        "frames": frames,
    }


@contextmanager
def trace_operation(trace, step_type, stage, **metadata):
    """Record only failed operations, leaving successful trace shape/behavior unchanged."""
    started = time.perf_counter()
    try:
        yield
    except Exception as error:
        details = describe_error(error, stage)
        trace.append(
            {
                "type": step_type,
                "status": "error",
                "stage": stage,
                **metadata,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "error": details["message"],
                "error_details": details,
            }
        )
        raise
