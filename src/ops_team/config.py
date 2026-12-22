"""Application settings loaded from environment variables."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent


def find_project_dir(working_dir: Path) -> Path:
    """Folder with alembic.ini, migrations/ and evals/: the working directory, else the checkout.

    In the container the package is installed in site-packages, away from those files.
    """
    if (working_dir / "alembic.ini").is_file():
        return working_dir
    return PACKAGE_DIR.parents[1]


PROJECT_DIR = find_project_dir(Path.cwd())

# Public local-only defaults; production and live Slack refuse them.
LOCAL_API_KEY = "sat_local_development_key_not_secret"
LOCAL_SIGNING_SECRET = "sat_local_signing_secret_not_secret"
LOCAL_DB_APP_PASSWORD = "local-app-pw"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["local", "production"] = "local"
    provider: Literal["fake", "anthropic"] = "fake"
    slack_transport: Literal["simulator", "live"] = "simulator"

    database_url_admin: str = "sqlite:///./ops_team.db"
    database_url_app: str = "sqlite:///./ops_team.db"
    postgres_app_password: SecretStr = SecretStr(LOCAL_DB_APP_PASSWORD)

    api_key: SecretStr = SecretStr(LOCAL_API_KEY)
    anthropic_api_key: SecretStr = SecretStr("")
    anthropic_model: str = "claude-sonnet-5-5"

    slack_bot_token: SecretStr = SecretStr("")
    slack_signing_secret: SecretStr = SecretStr(LOCAL_SIGNING_SECRET)
    # Comma-separated Slack member IDs (U0123ABCD) allowed to press Approve or Reject.
    slack_approver_ids: str = ""

    # Kill switch: true stops the agents from taking new requests, without a redeploy.
    automation_paused: bool = False

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"

    @property
    def approver_ids(self) -> frozenset[str]:
        return frozenset(p.strip() for p in self.slack_approver_ids.split(",") if p.strip())

    @property
    def slack_routes_enabled(self) -> bool:
        """Off in production with the simulator, where the signing secret is the public default."""
        return self.slack_transport == "live" or self.app_env == "local"

    @model_validator(mode="after")
    def _fail_fast_on_unsafe_settings(self) -> Settings:
        problems: list[str] = []
        if self.app_env == "production":
            if self.api_key.get_secret_value() in ("", LOCAL_API_KEY):
                problems.append("API_KEY must be set to a non-default value")
            if self.postgres_app_password.get_secret_value() in ("", LOCAL_DB_APP_PASSWORD):
                problems.append("POSTGRES_APP_PASSWORD must be set to a non-default value")
        if self.slack_transport == "live":
            if self.slack_signing_secret.get_secret_value() in ("", LOCAL_SIGNING_SECRET):
                problems.append("SLACK_SIGNING_SECRET must be set to a non-default value")
            if not self.slack_bot_token.get_secret_value():
                problems.append("SLACK_BOT_TOKEN is required when SLACK_TRANSPORT=live")
            if not self.approver_ids:
                problems.append("SLACK_APPROVER_IDS is required when SLACK_TRANSPORT=live")
        if self.provider == "anthropic" and not self.anthropic_api_key.get_secret_value():
            problems.append("ANTHROPIC_API_KEY is required when PROVIDER=anthropic")
        if problems:
            raise ValueError("Invalid settings: " + "; ".join(problems))
        return self
