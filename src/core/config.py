"""Đọc configs/*.yaml + .env (DATABASE_URL, LLM_*), trả về settings."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.domain.documents import RetrievalMethod
from src.domain.evaluation import MAX_RUN_HITS

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"  # Dùng chung cho embedding và LLM


class Settings(BaseSettings):
    """Biến môi trường, xem `.env.example`. Tên field = tên biến viết thường."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str | None = None

    llm_provider: str = "openrouter"  # openai | openrouter | gemini, kiểm tra ở make_llm
    llm_model: str = ""
    llm_api_key: SecretStr | None = None

    embedding_model: str = "openai/text-embedding-3-small"
    embedding_dim: int = Field(default=1536, ge=1)  # Phải khớp số chiều gốc của embedding_model
    embedding_base_url: str = OPENROUTER_BASE_URL
    openrouter_api_key: SecretStr | None = None

    data_dir: Path = Path("data")
    config_path: Path = Path("configs/base.yaml")

    # True: API dùng service giả đọc fixture (không cần DB, không cần API key).
    use_fakes: bool = False
    # Địa chỉ API mà UI gọi.
    api_base_url: str = "http://localhost:8000/api/v1"
    max_upload_mb: int = Field(default=25, ge=1)


@lru_cache
def get_settings() -> Settings:
    """Settings dùng chung toàn app; đọc .env một lần."""
    return Settings()


class RetrievalConfig(BaseModel):
    """Mục `retrieval` trong configs/*.yaml."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    top_k: int = Field(default=5, ge=1, le=MAX_RUN_HITS)
    methods: list[RetrievalMethod] = Field(default=["bm25", "dense", "hybrid_rrf"])
    rrf_k: int = Field(default=60, ge=1)
    candidates: int = Field(default=50, ge=1)  # Top mỗi method trước khi fusion (contract mục 4)

    @model_validator(mode="after")
    def _check_candidates(self) -> RetrievalConfig:
        # Ít candidates hơn top_k thì hybrid trả thiếu kết quả dù corpus đủ chunk khớp
        if self.candidates < self.top_k:
            raise ValueError(f"candidates ({self.candidates}) phải >= top_k ({self.top_k})")
        return self


def load_retrieval_config(path: Path) -> RetrievalConfig:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return RetrievalConfig.model_validate(data.get("retrieval") or {})


class GenerationConfig(BaseModel):
    """Mục `generation` trong configs/*.yaml."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt: Path = Path("prompts/answer.v2.md")  # Tương đối theo thư mục file config
    max_context_chunks: int = Field(default=5, ge=1)


def load_generation_config(path: Path) -> GenerationConfig:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    config = GenerationConfig.model_validate(data.get("generation") or {})
    return config.model_copy(update={"prompt": path.parent / config.prompt})
