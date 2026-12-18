from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized backend configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Application AI Chatbot"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    log_level: str = "INFO"

    # Database
    database_url: str = "postgresql+asyncpg://chatbot:chatbot@localhost:5432/chatbot"
    sync_database_url: str = "postgresql+psycopg://chatbot:chatbot@localhost:5432/chatbot"

    # JWT Authentication
    jwt_secret_key: str = Field(
        default="dev-only-insecure-secret-key-change-in-production-32bytes",
        min_length=16,
    )
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "app-chatbot-auth"
    jwt_audience: str = "app-chatbot-api"
    jwt_expire_minutes: int = 60

    # LiteLLM AI Provider (Server-controlled only)
    ai_model: str = "gemini/gemini-3.5-flash-lite"
    allowed_ai_models: str = (
        "gemini/gemini-3.5-flash-lite,gemini/gemini-2.5-flash,"
        "openai/gpt-4o-mini,anthropic/claude-3-5-sonnet-latest,ollama/llama3.1"
    )
    ai_temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    ai_max_output_tokens: int = Field(default=1024, ge=64, le=16384)
    ai_timeout_seconds: int = Field(default=45, ge=5, le=180)
    ai_max_retries: int = Field(default=2, ge=0, le=5)

    # Provider API keys (backend-only)
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    ollama_api_base: str | None = None

    # Embeddings & RAG
    embedding_provider: Literal["fastembed", "mock"] = "fastembed"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dimension: int = 384
    rag_chunk_size: int = Field(default=700, ge=100, le=4000)
    rag_chunk_overlap: int = Field(default=120, ge=0, le=1000)
    rag_top_k: int = Field(default=5, ge=1, le=20)
    rag_min_similarity: float = Field(default=0.35, ge=0.0, le=1.0)

    # Security & Rate Limiting
    redis_url: str | None = None
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    rate_limit_requests: int = Field(default=30, ge=1)
    rate_limit_window_seconds: int = Field(default=60, ge=1)
    auth_login_max_attempts_per_ip: int = Field(default=5, ge=1)
    auth_login_max_attempts_per_account: int = Field(default=10, ge=1)
    auth_login_window_seconds: int = Field(default=60, ge=1)
    max_request_body_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    conversation_context_messages: int = Field(default=10, ge=2, le=50)

    # Agentic Orchestration & Redis Short-Term Memory
    agent_max_iterations: int = Field(default=6, ge=1, le=12)
    agent_execution_timeout_seconds: int = Field(default=60, ge=10, le=180)
    agent_memory_max_messages: int = Field(default=20, ge=4, le=50)
    agent_session_ttl_seconds: int = Field(default=1800, ge=60, le=86400)
    agent_pending_action_ttl_seconds: int = Field(default=600, ge=60, le=3600)

    @field_validator("ai_model")
    @classmethod
    def validate_ai_model_format(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or "/" not in cleaned:
            raise ValueError(
                "AI_MODEL must be specified in LiteLLM '<provider>/<model>' format"
            )
        return cleaned

    @property
    def allowed_models_list(self) -> list[str]:
        return [m.strip() for m in self.allowed_ai_models.split(",") if m.strip()]

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def validate_startup(self) -> None:
        """Verify critical startup invariants without leaking secrets."""
        if self.ai_model not in self.allowed_models_list:
            raise ValueError(
                f"Configured AI_MODEL '{self.ai_model}' is not in ALLOWED_AI_MODELS."
            )
        if self.app_env in {"staging", "production"}:
            if "dev-only" in self.jwt_secret_key or "<" in self.jwt_secret_key:
                raise ValueError(
                    "JWT_SECRET_KEY must be set to a strong managed secret in staging/production."
                )
            if len(self.jwt_secret_key) < 32:
                raise ValueError("JWT_SECRET_KEY must be at least 32 characters in production.")
        if self.app_env == "production":
            origins = self.cors_origins_list
            if not origins:
                raise ValueError("CORS_ORIGINS must be explicitly configured in production.")
            for origin in origins:
                if origin == "*" or "<" in origin:
                    raise ValueError(
                        "CORS_ORIGINS must not contain wildcards or placeholders in production."
                    )
                parsed = urlparse(origin)
                host = (parsed.hostname or "").lower()
                if parsed.scheme != "https" or not host:
                    raise ValueError(
                        f"Production CORS origin '{origin}' must use https://."
                    )
                if host in {"localhost", "127.0.0.1", "0.0.0.0"}:
                    raise ValueError(
                        f"Production CORS origin '{origin}' must not reference localhost."
                    )

    def active_provider_name(self) -> str:
        return self.ai_model.split("/", 1)[0].lower()

    def is_provider_configured(self) -> bool:
        provider = self.active_provider_name()
        if provider == "gemini":
            return bool(self.gemini_api_key and "<" not in self.gemini_api_key)
        if provider == "openai":
            return bool(self.openai_api_key and "<" not in self.openai_api_key)
        if provider == "anthropic":
            return bool(self.anthropic_api_key and "<" not in self.anthropic_api_key)
        if provider == "ollama":
            return bool(self.ollama_api_base)
        return False


@lru_cache
def get_settings() -> Settings:
    return Settings()
