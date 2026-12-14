"""LLM gọi endpoint chat tương thích OpenAI: dùng chung cho OpenAI, OpenRouter và Gemini."""

from __future__ import annotations

import base64
from typing import Any

from openai import OpenAI, OpenAIError

from src.core.config import OPENROUTER_BASE_URL, Settings
from src.core.errors import LLMError
from src.domain.ports import ChatTurn, LLMResponse, ToolCall

# Provider → base URL; cả ba nhận cùng request /chat/completions của OpenAI SDK
BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "openrouter": OPENROUTER_BASE_URL,
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
}


VLM_MAX_TOKENS = 2048


class OpenAICompatibleLLM:
    """Implement `LLMClient`. Tạo qua `make_llm` theo `LLM_PROVIDER`.

    Retry dùng cơ chế sẵn của OpenAI SDK (429, 5xx, timeout, lỗi kết nối) như embedder.
    Lỗi còn lại sau đó → `LLMError`.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        client: OpenAI | None = None,
    ) -> None:
        self.model = model
        self._client = client or OpenAI(
            api_key=api_key, base_url=base_url, max_retries=3, timeout=60.0
        )

    def complete(
        self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 1024
    ) -> LLMResponse:
        try:
            resp = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except OpenAIError as e:
            raise LLMError(f"gọi LLM thất bại ({self.model}): {e}") from e

        text = self._text(resp, max_tokens)
        usage = resp.usage
        return LLMResponse(
            text=text,
            model=resp.model or self.model,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
        )

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        tool_choice: str | dict[str, Any] = "auto",
        max_tokens: int = 1024,
        timeout: float | None = None,
    ) -> ChatTurn:
        """Một lượt chat có function calling (agent loop). `temperature = 0`.

        `tool_choice`: "auto", "none" hoặc {"type": "function", "function": {"name": ...}}.
        `timeout`: thời gian còn lại của request; có thì không retry để không vượt deadline.
        """
        client = (
            self._client
            if timeout is None
            else self._client.with_options(timeout=timeout, max_retries=0)
        )
        try:
            resp = client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                temperature=0.0,
                max_tokens=max_tokens,
            )
        except OpenAIError as e:
            raise LLMError(f"gọi LLM thất bại ({self.model}): {e}") from e
        choice = resp.choices[0] if resp.choices else None
        if choice is None:
            raise LLMError(f"LLM trả nội dung rỗng ({self.model})")
        calls = [
            ToolCall(
                id=c.id,
                name=c.function.name,
                arguments=c.function.arguments or "{}",
                extra_content=(getattr(c, "model_extra", None) or {}).get("extra_content"),
            )
            for c in (choice.message.tool_calls or [])
        ]
        text = None if calls else self._text(resp, max_tokens)
        usage = resp.usage
        return ChatTurn(
            text=text,
            tool_calls=calls,
            model=resp.model or self.model,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
        )

    def describe_image(
        self,
        prompt: str,
        png: bytes,
        schema: dict[str, Any],
        *,
        max_tokens: int = VLM_MAX_TOKENS,
    ) -> str:
        """Một ảnh PNG + prompt → chuỗi JSON theo `schema`. Implement `ImageDescriber`."""
        image_url = "data:image/png;base64," + base64.b64encode(png).decode()
        try:
            resp = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": image_url}},
                        ],
                    }
                ],
                temperature=0.0,
                max_tokens=max_tokens,
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "figure", "strict": True, "schema": schema},
                },
            )
        except OpenAIError as e:
            raise LLMError(f"gọi VLM thất bại ({self.model}): {e}") from e
        return self._text(resp, max_tokens)

    def _text(self, resp: Any, max_tokens: int) -> str:
        choice = resp.choices[0] if resp.choices else None
        # Câu trả lời bị cắt giữa chừng vẫn có thể chứa marker [n]: không coi là trả lời đủ
        if choice and choice.finish_reason == "length":
            raise LLMError(f"LLM dừng vì chạm max_tokens={max_tokens} ({self.model})")
        if choice and choice.finish_reason == "content_filter":
            raise LLMError(f"LLM chặn nội dung bởi content filter ({self.model})")
        text = choice.message.content if choice else None
        if not text:
            raise LLMError(f"LLM trả nội dung rỗng ({self.model})")
        return text


def make_llm(settings: Settings) -> OpenAICompatibleLLM:
    """LLM theo .env (LLM_PROVIDER, LLM_MODEL, LLM_API_KEY)."""
    if settings.llm_provider not in BASE_URLS:
        raise LLMError(f"LLM_PROVIDER phải là một trong {', '.join(BASE_URLS)}")
    if not settings.llm_model:
        raise LLMError("cần LLM_MODEL trong .env")
    api_key = settings.llm_api_key
    if api_key is None or not api_key.get_secret_value():
        raise LLMError("cần LLM_API_KEY trong .env")
    return OpenAICompatibleLLM(
        api_key=api_key.get_secret_value(),
        model=settings.llm_model,
        base_url=BASE_URLS[settings.llm_provider],
    )
