"""Application settings loaded from environment variables / .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram Bot
    bot_token: str = Field(..., min_length=10, description="Telegram Bot API token")
    bot_url: str = Field(default="https://t.me/devocionales_bot")
    admin_chat_id: int = Field(..., description="Telegram user/chat ID of the bot administrator")
    support_contact: str = Field(default="@vrykov")

    # Database
    database_url: str = Field(
        default="postgresql+psycopg://devocionales:change-me@localhost:5432/devocionales_db"
    )

    # Content & Runtime
    content_folder: Path = Field(default=Path("files"))
    environment: Literal["production", "staging", "test"] = Field(default="production")
    log_level: str = Field(default="INFO")

    # Scheduling & Delivery
    delivery_poll_seconds: int = Field(default=60, ge=5, le=900)
    health_check_minutes: int = Field(default=5, ge=1, le=60)
    default_skipped_timezone: str = Field(default="America/Los_Angeles")
    default_skipped_hour: int = Field(default=22, ge=0, le=23)
    max_send_retries: int = Field(default=3, ge=0, le=10)
    max_resend_delay_seconds: int = Field(default=300, ge=1, le=3600)

    # Feature Flags
    enable_studies: bool = Field(default=False)
    send_documents_in_test: bool = Field(default=False)

    # Phase 4: Telegram Mini App
    webapp_url: str | None = Field(default=None)

    # Optional support/donation text (kept out of source code)
    donation_url: str | None = Field(default=None)
    donation_bank_details: str | None = Field(default=None)

    @field_validator("default_skipped_timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        # Raises ZoneInfoNotFoundError if invalid IANA timezone
        ZoneInfo(value)
        return value

    @field_validator("webapp_url", "donation_url", "donation_bank_details", mode="before")
    @classmethod
    def empty_str_to_none(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def is_test(self) -> bool:
        return self.environment == "test"

    @property
    def json_dir(self) -> Path:
        return self.content_folder / "json"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance (call get_settings.cache_clear() in tests)."""
    return Settings()  # type: ignore[call-arg]
