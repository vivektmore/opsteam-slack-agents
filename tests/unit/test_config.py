"""Settings fail fast on unsafe production or live-Slack configuration."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from ops_team.config import Settings, find_project_dir


def test_local_defaults_start_and_hide_secrets() -> None:
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.app_env == "local"
    assert "sat_local" not in repr(cfg)


def test_production_refuses_public_default_keys() -> None:
    with pytest.raises(ValidationError, match="API_KEY must be set"):
        Settings(_env_file=None, app_env="production")  # type: ignore[call-arg]


def test_live_slack_needs_real_signing_secret_and_token() -> None:
    with pytest.raises(ValidationError, match="SLACK_BOT_TOKEN"):
        Settings(  # type: ignore[call-arg]
            _env_file=None, slack_transport="live", slack_signing_secret="s" * 32
        )
    cfg = Settings(  # type: ignore[call-arg]
        _env_file=None,
        slack_transport="live",
        slack_signing_secret="s" * 32,
        slack_bot_token="xoxb-test",
        slack_approver_ids="U0ONE, U0TWO,",
    )
    assert cfg.slack_transport == "live"
    assert cfg.approver_ids == {"U0ONE", "U0TWO"}


def test_live_slack_needs_an_approver_list() -> None:
    with pytest.raises(ValidationError, match="SLACK_APPROVER_IDS"):
        Settings(  # type: ignore[call-arg]
            _env_file=None,
            slack_transport="live",
            slack_signing_secret="s" * 32,
            slack_bot_token="xoxb-test",
        )


def test_project_files_are_found_from_the_working_directory_or_the_checkout(tmp_path: Path) -> None:
    assert (find_project_dir(tmp_path) / "migrations").is_dir()
    (tmp_path / "alembic.ini").touch()
    assert find_project_dir(tmp_path) == tmp_path
