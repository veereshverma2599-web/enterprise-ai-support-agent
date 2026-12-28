"""Application settings, loaded from environment variables or a local .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Application
    app_name: str = "Enterprise AI Support Agent"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_format: Literal["json", "text"] = "text"
    bootstrap_on_startup: bool = True

    # Security. API_KEYS format: "<key>:<username>:<role>,<key>:<username>:<role>"
    auth_enabled: bool = False
    api_keys: SecretStr = SecretStr("")
    dev_user: str = "alice.johnson"
    allow_self_approval: bool = False

    # Storage. SQLite is the zero-setup default; Docker Compose uses PostgreSQL.
    data_dir: Path = PROJECT_ROOT / "data"
    storage_dir: Path = PROJECT_ROOT / "storage"
    database_url: str = ""

    # Embeddings and reranking
    embedding_provider: Literal["sentence-transformers", "hashing"] = "sentence-transformers"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    reranker_provider: Literal["cross-encoder", "lexical"] = "cross-encoder"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    # Chunking (characters)
    chunk_size: int = Field(default=900, ge=100, le=8000)
    chunk_overlap: int = Field(default=120, ge=0)
    max_upload_mb: int = Field(default=10, ge=1, le=100)

    # Retrieval
    retrieval_candidates: int = Field(default=20, ge=1, le=200)
    retrieval_top_k: int = Field(default=4, ge=1, le=20)
    rrf_k: int = Field(default=60, ge=1)
    min_relevance: float = Field(default=0.005, ge=0.0, le=1.0)

    # LLM. "local" is a free, deterministic, rule-based model; "bedrock" is a real LLM.
    llm_provider: Literal["local", "bedrock"] = "local"
    bedrock_model_id: str = "global.anthropic.claude-opus-5-6"
    aws_region: str = "us-east-1"
    llm_max_tokens: int = Field(default=16000, ge=256)

    # Agent
    max_agent_steps: int = Field(default=6, ge=1, le=20)
    history_turns: int = Field(default=6, ge=0, le=50)

    @model_validator(mode="after")
    def _check(self) -> "Settings":
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")
        if self.app_env == "production" and not self.auth_enabled:
            raise ValueError("AUTH_ENABLED must be true when APP_ENV=production")
        if self.auth_enabled and not self.api_keys.get_secret_value().strip():
            raise ValueError("API_KEYS must be set when AUTH_ENABLED=true")
        if not self.database_url:
            self.database_url = f"sqlite:///{(self.storage_dir / 'support.db').as_posix()}"
        return self

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")


@lru_cache
def get_settings() -> Settings:
    return Settings()
