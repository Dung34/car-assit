"""Đọc configs/*.yaml + .env (DATABASE_URL, LLM_*), trả về settings."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.domain.documents import RetrievalMethod
from src.domain.evaluation import MAX_RUN_HITS

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"  # Dùng chung cho embedding và LLM
_PROMPT_HEADER_COMMENT = re.compile(r"\A\s*<!--.*?-->\s*", re.DOTALL)


class Settings(BaseSettings):
    """Biến môi trường, xem `.env.example`. Tên field = tên biến viết thường."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str | None = None

    llm_provider: str = "openrouter"  # openai | openrouter | gemini, kiểm tra ở make_llm
    llm_model: str = ""
    llm_api_key: SecretStr | None = None

    # VLM đọc trang brochure (ingestion/brochure), gọi Gemini trực tiếp, tách khỏi LLM trả lời.
    brochure_vlm_model: str = "gemini-3.5-flash-lite"
    brochure_vlm_api_key: SecretStr | None = None
    brochure_vlm_rpm: int = Field(default=10, ge=1)  # Giới hạn call/phút của key; gọi tuần tự

    embedding_model: str = "openai/text-embedding-3-small"
    embedding_dim: int = Field(default=1536, ge=1)  # Phải khớp số chiều gốc của embedding_model
    embedding_base_url: str = OPENROUTER_BASE_URL
    openrouter_api_key: SecretStr | None = None

    data_dir: Path = Path("data")
    config_path: Path = Path("configs/base.yaml")
    # Use pinned reviewed PDF text through the common ingestion/index/export workflow.
    reviewed_ocr: bool = False


@lru_cache
def get_settings() -> Settings:
    """Settings dùng chung toàn app; đọc .env một lần."""
    return Settings()


class RerankConfig(BaseModel):
    """Mục `retrieval.rerank`: xếp lại ứng viên trước khi trả lời (scripts.ask, agent)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    backend: Literal["openrouter"] = "openrouter"
    model: str = "mongodb/rerank-3"
    candidates: int = Field(default=20, ge=1, le=100)  # Số ứng viên đưa vào reranker


class RetrievalConfig(BaseModel):
    """Mục `retrieval` trong configs/*.yaml."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    top_k: int = Field(default=5, ge=1, le=MAX_RUN_HITS)
    methods: list[RetrievalMethod] = Field(default=["bm25", "dense", "hybrid_rrf"])
    rrf_k: int = Field(default=60, ge=1)
    candidates: int = Field(default=50, ge=1)  # Top mỗi method trước khi fusion (contract mục 4)
    rerank: RerankConfig | None = None  # None: không rerank

    @model_validator(mode="after")
    def _check_candidates(self) -> RetrievalConfig:
        # Ít candidates hơn top_k thì hybrid trả thiếu kết quả dù corpus đủ chunk khớp
        if self.candidates < self.top_k:
            raise ValueError(f"candidates ({self.candidates}) phải >= top_k ({self.top_k})")
        # Hybrid trả tối đa `candidates` mỗi method: rerank xin nhiều hơn thì nhận thiếu ứng viên
        if self.rerank is not None and self.rerank.candidates > self.candidates:
            raise ValueError(
                f"rerank.candidates ({self.rerank.candidates}) "
                f"phải <= candidates ({self.candidates})"
            )
        return self


class FigureConfig(BaseModel):
    """Mục `ingestion.figures` trong configs/*.yaml."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    min_size_pt: float = Field(default=40, gt=0)  # Bỏ cụm nét nhỏ hơn: icon lẻ, dấu gạch
    bbox_padding_pt: float = Field(default=15, ge=0)
    render_dpi: int = Field(default=200, ge=72)
    margin_top_pt: float = Field(default=30, ge=0)  # Dải header, footer không chứa hình
    margin_bottom_pt: float = Field(default=34, ge=0)


class IngestionConfig(BaseModel):
    """Mục `ingestion` trong configs/*.yaml."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    chunker: Literal["fixed", "structured"] = "fixed"
    chunk_size: int = 800
    chunk_overlap: int = 100
    figures: FigureConfig = FigureConfig()


def load_prompt(path: Path) -> tuple[str, str]:
    """Trả (version, template). version = tên file bỏ đuôi (`agent.v9`).

    Bỏ comment HTML đầu file: đó là ghi chú cho người sửa prompt, không gửi cho LLM.
    """
    text = path.read_text(encoding="utf-8")
    return path.stem, _PROMPT_HEADER_COMMENT.sub("", text, count=1)


class AgentConfig(BaseModel):
    """Mục `agent` trong configs/*.yaml (docs/AGENT.md mục 2)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt: Path = Path("prompts/agent.v13.md")  # Tương đối theo thư mục file config
    max_steps: int = Field(default=6, ge=1)  # Số lượt gọi LLM, kể cả lượt cuối không có tool
    max_tool_calls: int = Field(default=8, ge=1)
    max_same_call: int = Field(default=2, ge=1)  # Cùng tool + cùng input quá số này → chặn
    top_k: int = Field(default=5, ge=1, le=8)  # Số chunk mỗi lần search_docs
    total_timeout_s: float = Field(default=45, gt=0, le=120)  # Wall-clock cho cả request
    # Trần token (input + output) cả request; tới 80% thì ép final_answer
    max_total_tokens: int = Field(default=24000, ge=100)
    # Trần token đầu ra mỗi lượt LLM: final_answer dài (bảng, nhiều mục) bị cắt thì JSON hỏng
    max_output_tokens: int = Field(default=2048, ge=100, le=8000)


class ToolsConfig(BaseModel):
    """Mục `tools` trong configs/*.yaml: giới hạn thời gian khi chạy tool (registry, /tools)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tool_timeout_s: float = Field(default=10, gt=0, le=60)
    total_timeout_s: float = Field(default=45, gt=0, le=120)


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AppConfig(_Strict):
    """configs/base.yaml: mỗi mục một model; mục hoặc khoá sai tên thì báo lỗi."""

    ingestion: IngestionConfig = IngestionConfig()
    retrieval: RetrievalConfig = RetrievalConfig()
    agent: AgentConfig = AgentConfig()
    tools: ToolsConfig = ToolsConfig()


def load_config(path: Path) -> AppConfig:
    """Đọc và validate cả file config một lần; đường dẫn prompt tính theo thư mục file config."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: config phải là mapping các mục")
    config = AppConfig.model_validate({key: value or {} for key, value in data.items()})
    base = path.parent
    return config.model_copy(
        update={
            "agent": config.agent.model_copy(update={"prompt": base / config.agent.prompt}),
        }
    )


def load_retrieval_config(path: Path) -> RetrievalConfig:
    return load_config(path).retrieval


def load_ingestion_config(path: Path) -> IngestionConfig:
    return load_config(path).ingestion


def load_agent_config(path: Path) -> AgentConfig:
    return load_config(path).agent


def load_tools_config(path: Path) -> ToolsConfig:
    return load_config(path).tools
