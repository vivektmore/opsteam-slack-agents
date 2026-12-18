from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy.orm import Session, sessionmaker

from ops_team.bootstrap import seed_kb
from ops_team.config import Settings
from ops_team.db import build_engine, build_session_factory
from ops_team.models import Base


@pytest.fixture()
def settings() -> Settings:
    return Settings(
        database_url_admin="sqlite:///:memory:",
        database_url_app="sqlite:///:memory:",
        api_key="test-sat-key",
        slack_signing_secret="test-signing-secret",
    )


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = build_session_factory(engine)
    seed_kb(factory)
    try:
        yield factory
    finally:
        engine.dispose()
