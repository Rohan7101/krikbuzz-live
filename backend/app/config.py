"""Environment configuration with fail-fast validation and secret redaction."""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    database_url: str = "postgresql+psycopg://krikbuzz:krikbuzz@localhost:5432/krikbuzz"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 720

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    enable_simulator: bool = True
    simulator_interval_seconds: float = 2.5
    demo_match_id: str = "demo"
    demo_overs_per_innings: int = 5

    seed_admin_email: str = ""
    seed_admin_password: str = ""
    seed_admin_name: str = "Match Admin"

    seed_fan_email: str = ""
    seed_fan_password: str = ""
    seed_fan_name: str = "Demo Fan"

    openrouter_api_key: str = ""
    openrouter_model: str = "nvidia/nemotron-3.5-super-vl:free"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_timeout_seconds: float = 6.0
    openrouter_reasoning_enabled: bool = False

    chat_rate_limit_max: int = 5
    chat_rate_limit_window_seconds: int = 10

    environment: str = "development"
    log_level: str = "INFO"

    @field_validator("jwt_secret")
    @classmethod
    def validate_jwt_secret(cls, value: str) -> str:
        if not value or len(value.strip()) < 16:
            raise ValueError(
                "JWT_SECRET must be set and at least 16 characters long."
            )
        return value.strip()

    @field_validator("simulator_interval_seconds")
    @classmethod
    def validate_interval(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("SIMULATOR_INTERVAL_SECONDS must be positive.")
        return value

    @field_validator("demo_overs_per_innings")
    @classmethod
    def validate_overs(cls, value: int) -> int:
        if value < 1 or value > 50:
            raise ValueError("DEMO_OVERS_PER_INNINGS must be between 1 and 50.")
        return value

    @property
    def cors_origins_list(self) -> List[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        if self.environment.lower() == "production" and "*" in origins:
            raise ValueError("Wildcard CORS origin '*' is forbidden in production.")
        return origins


_REDACT_PATTERN = re.compile(
    r"(?i)(authorization|bearer|token|password|jwt_secret|api[_-]?key)([\"'\s:=]+)([^\s,\"'}]+)"
)


class SecretRedactingFilter(logging.Filter):
    """Redacts tokens, passwords, and API keys from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
            redacted = _REDACT_PATTERN.sub(r"\1\2[REDACTED]", message)
            if redacted != message:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    redactor = SecretRedactingFilter()
    if not root.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
        )
        handler.setFormatter(formatter)
        handler.addFilter(redactor)
        root.addHandler(handler)
    else:
        for handler in root.handlers:
            if not any(isinstance(f, SecretRedactingFilter) for f in handler.filters):
                handler.addFilter(redactor)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
