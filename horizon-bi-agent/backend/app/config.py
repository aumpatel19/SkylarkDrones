"""Environment-driven configuration via pydantic-settings.

All secrets and deployment knobs are read from environment variables (or a
local .env during development). Nothing sensitive is ever hardcoded.
"""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # monday.com
    monday_api_token: str = ""
    monday_deals_board_id: str = ""
    monday_work_orders_board_id: str = ""

    # Groq (OpenAI-compatible LLM API)
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # CORS (comma-separated in env)
    allowed_origins: str = "http://localhost:5173"

    # Cache
    cache_ttl_seconds: int = 300

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def monday_configured(self) -> bool:
        return bool(
            self.monday_api_token
            and self.monday_deals_board_id
            and self.monday_work_orders_board_id
        )

    @property
    def llm_configured(self) -> bool:
        return bool(self.groq_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
