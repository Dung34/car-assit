from pathlib import Path

import pytest
from pydantic import ValidationError

from src.core.config import RetrievalConfig, Settings, load_generation_config

ENV_VARS = (
    "DATABASE_URL",
    "EMBEDDING_MODEL",
    "EMBEDDING_DIM",
    "EMBEDDING_BASE_URL",
    "OPENROUTER_API_KEY",
    "DATA_DIR",
    "LLM_PROVIDER",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def test_defaults_match_env_example():
    s = Settings(_env_file=None)
    assert s.embedding_model == "openai/text-embedding-3-small"
    assert s.embedding_dim == 1536
    assert s.embedding_base_url == "https://openrouter.ai/api/v1"
    assert s.openrouter_api_key is None
    assert s.database_url is None
    assert s.llm_provider == "openrouter"


def test_env_example_has_every_embedding_var():
    example = (Path(__file__).parents[2] / ".env.example").read_text(encoding="utf-8")
    for name in ("EMBEDDING_MODEL", "EMBEDDING_DIM", "EMBEDDING_BASE_URL", "OPENROUTER_API_KEY"):
        assert f"\n{name}=" in example


def test_reads_env_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OPENROUTER_API_KEY=sk-or-test\nEMBEDDING_MODEL=other/model\n", encoding="utf-8")
    s = Settings(_env_file=env)
    assert s.openrouter_api_key.get_secret_value() == "sk-or-test"
    assert s.embedding_model == "other/model"


def test_environment_overrides_env_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("EMBEDDING_MODEL=from/file\n", encoding="utf-8")
    monkeypatch.setenv("EMBEDDING_MODEL", "from/env")
    assert Settings(_env_file=env).embedding_model == "from/env"


def test_api_key_hidden_in_repr(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret")
    assert "sk-or-secret" not in repr(Settings(_env_file=None))


def test_reads_embedding_dim(monkeypatch):
    monkeypatch.setenv("EMBEDDING_DIM", "3072")
    assert Settings(_env_file=None).embedding_dim == 3072


def test_top_k_capped_by_run_file_limit():
    RetrievalConfig(top_k=50)
    with pytest.raises(ValidationError):
        RetrievalConfig(top_k=51)


def test_candidates_must_cover_top_k():
    RetrievalConfig(top_k=5, candidates=5)
    with pytest.raises(ValidationError, match="candidates"):
        RetrievalConfig(top_k=5, candidates=3)


def test_generation_config_resolves_prompt_next_to_config():
    path = Path(__file__).parents[2] / "configs" / "base.yaml"
    config = load_generation_config(path)
    assert config.prompt == path.parent / "prompts" / "answer.v2.md"
    assert config.prompt.is_file()
    assert config.max_context_chunks == 5


def test_generation_config_rejects_unknown_key(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text("generation:\n  max_chunks: 3\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_generation_config(path)
