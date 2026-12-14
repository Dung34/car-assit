"""Exception dùng chung cho toàn app. `code` là `error.code` trong body lỗi của API v1."""

from __future__ import annotations


class AppError(Exception):
    """Lỗi có mã theo docs/DATA.md mục 9; API map `code` sang HTTP status."""

    code = "internal"
    status_code = 500

    def __init__(self, message: str = "") -> None:
        super().__init__(message or self.code)
        self.message = message or self.code


class ValidationFailed(AppError):
    code = "validation_error"
    status_code = 422


class UnsupportedFormat(AppError):
    code = "unsupported_format"
    status_code = 415


class LLMError(AppError):
    """Gọi LLM lỗi sau khi đã retry, hoặc thiếu cấu hình LLM (API trả 502)."""

    code = "llm_error"
    status_code = 502


class RetrievalError(AppError):
    """Embedding/vector store lỗi sau khi đã retry (API trả 502)."""

    code = "retrieval_error"
    status_code = 502


class NotFound(AppError):
    code = "not_found"
    status_code = 404


class Conflict(AppError):
    """Thao tác trùng hoặc trái trạng thái hiện tại (vd. upload file đã có ở phiên bản khác)."""

    code = "conflict"
    status_code = 409
