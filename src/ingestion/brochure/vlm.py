"""Gemini đọc một ảnh trang brochure → vùng, block text có quan hệ cha–con và bảng thô."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx2  # Transport của google-genai; bắt lỗi mạng để không dừng cả lệnh
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ConfigDict, ValidationError

from src.core.config import Settings, load_prompt

logger = logging.getLogger(__name__)
_PROMPTS = Path(__file__).resolve().parents[3] / "configs/prompts"
PROMPT_PATH = _PROMPTS / "brochure_page.v2.md"
TABLE_PROMPT_PATH = _PROMPTS / "brochure_tables.v2.md"

MAX_OUTPUT_TOKENS = 32768  # Trang spec dày có thể ra vài nghìn token JSON
THINKING_LEVEL = types.ThinkingLevel.LOW
# Đọc nhẹ: model chỉ khai báo vùng spec_table, không chép hàng; bảng đọc riêng theo vùng.
# Dùng khi trang quá dày: chép cả trang trong một call vượt hạn ~90 s của API (HTTP 503).
LIGHT_NOTE = (
    "TRANG NÀY DÀY: để tables là [] (không chép hàng bảng); vẫn khai báo đủ vùng spec_table "
    "trong zones với box_2d bao trọn bảng. Bảng sẽ được đọc riêng."
)
MAX_TEXT_LAYER_CHARS = 40000  # Trang spec Camry ~19k ký tự (~8k token); chỉ chặn PDF bất thường


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


ZoneKind = Literal[
    "title", "text", "diagram", "spec_table", "highlights", "image_caption", "footer", "other"
]
BlockType = Literal[
    "heading",
    "paragraph",
    "list_item",
    "diagram_node",
    "highlight",
    "caption",
    "footnote",
    "page_furniture",
]


class Zone(_Model):
    id: str
    kind: ZoneKind
    box_2d: list[int]  # [ymin, xmin, ymax, xmax], thang 0–1000; kiểm tra ở pipeline
    description: str


class Block(_Model):
    id: str
    zone_id: str
    type: BlockType
    level: int
    parent_id: str
    text: str


class SpecRow(_Model):
    section: str
    label: str
    values: list[str]
    footnote: str


class TableBody(_Model):
    title: str
    columns: list[str]
    rows: list[SpecRow]


class SpecTable(TableBody):
    zone_id: str


class ZoneTables(_Model):
    """Lần đọc thứ hai: bảng trong ảnh vùng cắt phóng to."""

    tables: list[TableBody]


class PageReading(_Model):
    # Thứ tự field là thứ tự model sinh: mô tả bố cục và chia vùng trước khi chép.
    layout_notes: str
    continues_previous: bool
    zones: list[Zone]
    blocks: list[Block]
    tables: list[SpecTable]


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int  # Gồm cả token thinking


class VLMError(RuntimeError):
    """Gọi VLM thất bại hoặc trả kết quả không dùng được; không chứa key."""


class GeminiPageReader:
    def __init__(self, api_key: str, model: str, rpm: int, prompt_path: Path = PROMPT_PATH) -> None:
        self.model = model
        self.thinking = THINKING_LEVEL.value
        self.prompt_version, self._prompt = load_prompt(prompt_path)
        self.table_prompt_version, self._table_prompt = load_prompt(TABLE_PROMPT_PATH)
        self._interval = 60.0 / rpm
        self._last_call = float("-inf")
        self._daily_quota_hit = False  # Đã hết quota theo ngày: không gọi tiếp trong lần chạy này
        retry = types.HttpRetryOptions(attempts=4, initial_delay=10.0, max_delay=60.0)
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=300_000, retry_options=retry),
        )
        self._config = types.GenerateContentConfig(
            temperature=0.0,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            response_mime_type="application/json",
            # response_schema không nhận additionalProperties của extra="forbid"
            response_json_schema=PageReading.model_json_schema(),
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH,
            thinking_config=types.ThinkingConfig(thinking_level=THINKING_LEVEL),
        )
        self._table_config = self._config.model_copy(
            update={"response_json_schema": ZoneTables.model_json_schema()}
        )
        logger.info(
            "VLM %s, prompt %s: ảnh trang (+ ảnh trang trước, + lớp chữ PDF) mỗi call, "
            "JSON schema PageReading, temperature 0, thinking %s, media HIGH, tối đa %d token "
            "ra, tối đa %d call/phút, SDK retry 4 lần khi 429/5xx",
            model,
            self.prompt_version,
            self.thinking,
            MAX_OUTPUT_TOKENS,
            rpm,
        )

    def read_page(
        self, png: bytes, *, previous_png: bytes | None, text_layer: str, light: bool = False
    ) -> tuple[PageReading, Usage]:
        contents: list = []
        if previous_png:
            contents += ["TRANG TRƯỚC (chỉ để hiểu ngữ cảnh, không chép):"]
            contents += [types.Part.from_bytes(data=previous_png, mime_type="image/png")]
        contents += ["TRANG CẦN CHÉP:", types.Part.from_bytes(data=png, mime_type="image/png")]
        prompt = f"{self._prompt}\n\n{LIGHT_NOTE}" if light else self._prompt
        return self._generate(contents, text_layer, prompt, self._config, PageReading)

    def read_tables(self, png: bytes, *, text_layer: str) -> tuple[ZoneTables, Usage]:
        contents = ["VÙNG CẮT:", types.Part.from_bytes(data=png, mime_type="image/png")]
        return self._generate(
            contents, text_layer, self._table_prompt, self._table_config, ZoneTables
        )

    def _generate(self, contents: list, text_layer: str, prompt: str, config, schema):
        if text_layer.strip():
            contents = [*contents, f"LỚP CHỮ PDF:\n```\n{text_layer[:MAX_TEXT_LAYER_CHARS]}\n```"]
        contents = [*contents, prompt]
        if self._daily_quota_hit:
            raise VLMError(f"{self.model}: đã hết quota theo ngày, bỏ qua call")
        wait = self._last_call + self._interval - time.monotonic()
        if wait > 0:
            logger.info("Chờ %.1fs cho giới hạn call/phút", wait)
            time.sleep(wait)
        self._last_call = time.monotonic()
        try:
            response = self._client.models.generate_content(
                model=self.model, contents=contents, config=config
            )
        except errors.APIError as exc:
            if exc.code == 429 and "per day" in (exc.message or "").lower():
                self._daily_quota_hit = True
                logger.error("%s: hết quota theo ngày; các call còn lại bị bỏ qua", self.model)
            raise VLMError(f"gọi {self.model} thất bại: HTTP {exc.code} {exc.status}") from None
        except httpx2.TransportError as exc:  # Mất kết nối, server ngắt, timeout sau khi hết retry
            raise VLMError(f"gọi {self.model} thất bại: {type(exc).__name__}") from None
        candidate = response.candidates[0] if response.candidates else None
        reason = candidate.finish_reason if candidate else None
        if reason != types.FinishReason.STOP:
            raise VLMError(f"{self.model} dừng bất thường: {reason}")
        try:
            reading = schema.model_validate_json(response.text or "")
        except ValidationError as exc:
            raise VLMError(f"{self.model} trả JSON sai schema: {exc.error_count()} lỗi") from None
        meta = response.usage_metadata
        usage = Usage(
            input_tokens=(meta.prompt_token_count or 0) if meta else 0,
            output_tokens=(
                (meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0) if meta else 0
            ),
        )
        return reading, usage


def make_page_reader(settings: Settings) -> GeminiPageReader:
    key = settings.brochure_vlm_api_key
    if key is None or not key.get_secret_value():
        raise VLMError("cần BROCHURE_VLM_API_KEY trong .env")
    return GeminiPageReader(
        key.get_secret_value(), settings.brochure_vlm_model, settings.brochure_vlm_rpm
    )
