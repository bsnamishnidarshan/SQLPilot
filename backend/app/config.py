from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: Literal["openai", "gemini", "groq", "together", "ollama", "vllm"] = "openai"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 20.0

    app_database_url: str = "sqlite+aiosqlite:///./data/sqlpilot_app.db"
    redis_url: str = "redis://localhost:6379/0"
    sandbox_data_dir: Path = Path("./data")
    artifacts_dir: Path = Path("./artifacts")

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    semantic_cache_threshold: float = 0.96
    max_sql_limit: int = 500
    sandbox_query_timeout_ms: int = 1500
    default_num_candidates: int = 3

    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
