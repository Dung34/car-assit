"""Client httpx cho API v1. UI chỉ nói chuyện với API qua module này."""

from __future__ import annotations

from typing import Any

import httpx

# Thông báo thân thiện theo ErrorBody.code
FRIENDLY_ERRORS = {
    "validation_error": "Dữ liệu nhập chưa hợp lệ",
    "unsupported_format": "Chỉ hỗ trợ file .pdf và .md",
    "not_found": "Không tìm thấy dữ liệu yêu cầu",
    "llm_error": "Dịch vụ sinh câu trả lời đang bận, vui lòng thử lại",
    "retrieval_error": "Dịch vụ tìm kiếm đang bận, vui lòng thử lại",
    "internal": "Hệ thống gặp lỗi, vui lòng thử lại sau",
}


def _filters_payload(
    doc_ids: list[str] | None, model: str | None, model_year: int | None
) -> dict[str, Any]:
    filters: dict[str, Any] = {}
    if doc_ids:
        filters["doc_ids"] = doc_ids
    if model:
        filters["model"] = model
    if model_year is not None:
        filters["model_year"] = model_year
    return {"filters": filters} if filters else {}


class ApiError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.detail = message

    @property
    def friendly(self) -> str:
        base = FRIENDLY_ERRORS.get(self.code, FRIENDLY_ERRORS["internal"])
        if self.code == "validation_error" and self.detail:
            return f"{base}: {self.detail}"
        return base


class ApiClient:
    def __init__(self, base_url: str, timeout: float = 60.0, transport=None) -> None:
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout, transport=transport
        )

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            resp = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ApiError("internal", f"Không kết nối được API: {exc}") from exc
        if resp.status_code >= 400:
            try:
                err = resp.json()["error"]
                raise ApiError(err["code"], err["message"])
            except (ValueError, KeyError):
                raise ApiError("internal", f"HTTP {resp.status_code}") from None
        return resp.json()

    def health(self) -> bool:
        try:
            return self._request("GET", "/health").get("status") == "ok"
        except ApiError:
            return False

    def documents(self) -> list[dict]:
        return self._request("GET", "/documents")

    def search(
        self,
        query: str,
        methods: list[str],
        top_k: int,
        doc_ids: list[str] | None,
        model: str | None = None,
        model_year: int | None = None,
    ) -> dict:
        body: dict[str, Any] = {"query": query, "methods": methods, "top_k": top_k}
        body.update(_filters_payload(doc_ids, model, model_year))
        return self._request("POST", "/search", json=body)

    def chat(
        self,
        question: str,
        method: str,
        top_k: int,
        doc_ids: list[str] | None,
        model: str | None = None,
        model_year: int | None = None,
    ) -> dict:
        body: dict[str, Any] = {"question": question, "method": method, "top_k": top_k}
        body.update(_filters_payload(doc_ids, model, model_year))
        return self._request("POST", "/chat", json=body)

    def ingest(self, filename: str, content: bytes, fields: dict[str, str]) -> dict:
        files = {"file": (filename, content)}
        data = {k: v for k, v in fields.items() if v not in ("", None)}
        return self._request("POST", "/ingest", files=files, data=data)
