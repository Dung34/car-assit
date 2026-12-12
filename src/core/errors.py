"""Exception dùng chung cho toàn app. `code` khớp ErrorBody.code của API v1."""

from __future__ import annotations


class AppError(Exception):
    """Lỗi có mã theo DATA-CONTRACT mục 6; API map `code` sang HTTP status."""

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
