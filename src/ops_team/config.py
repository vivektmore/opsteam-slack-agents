"""Application settings loaded from environment variables."""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    provider: Literal["fake", "anthropic"] = "fake"
    slack_transport: Literal["simulator", "live"] = "simulator"

    database_url_admin: str = "sqlite:///./ops_team.db"
    database_url_app: str = "sqlite:///./ops_team.db"
    postgres_app_password: str = "local-app-pw"

    api_key: str = "sat_local_development_key_not_secret"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-20250514"

    slack_bot_token: str = ""
    slack_signing_secret: str = "sat_local_signing_secret_not_secret"

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
