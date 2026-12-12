"""Tạo FastAPI app và đăng ký routes. Chạy: uvicorn src.api.main:app --reload"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from src.api.routes import chat, health, ingest, search
from src.core.errors import AppError

API_PREFIX = "/api/v1"


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def create_app() -> FastAPI:
    app = FastAPI(title="Car Assistant RAG API", version="1.0")
    for module in (health, ingest, search, chat):
        app.include_router(module.router, prefix=API_PREFIX)

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return _error(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in first.get("loc", []))
        return _error(422, "validation_error", f"{loc}: {first.get('msg', 'dữ liệu không hợp lệ')}")

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        return _error(500, "internal", "Lỗi hệ thống")

    return app


app = create_app()
