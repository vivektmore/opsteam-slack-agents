"""Idempotent migrations, least-privilege Postgres role setup, and shared KB seed."""

from __future__ import annotations


from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from ops_team.config import PROJECT_DIR, Settings
from ops_team.db import build_engine, build_session_factory, session_scope
from ops_team.models import Base, KBArticleRecord


def run_migrations(database_url: str) -> None:
    if database_url.startswith("sqlite"):
        engine = build_engine(database_url)
        Base.metadata.create_all(engine)
        engine.dispose()
        return

    cfg = Config(str(PROJECT_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


def ensure_postgres_app_role(engine: Engine, app_password: str) -> None:
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = 'opsteam_app'")).scalar()
        verb = "ALTER" if exists else "CREATE"
        stmt = sql.SQL("{} ROLE opsteam_app WITH LOGIN PASSWORD {}").format(
            sql.SQL(verb),
            sql.Literal(app_password),
        )
        conn.exec_driver_sql(stmt.as_string())
        conn.execute(text("GRANT opsteam_rw TO opsteam_app"))


def seed_kb(session_factory: sessionmaker[Session]) -> None:
    articles = [
        KBArticleRecord(
            slug="sales-packages",
            domain="sales_followup",
            title="Swanvik Group Standard Retainers",
            body="Core AI Ops package starts at 2-week discovery with 99.5% uptime SLA.",
        ),
        KBArticleRecord(
            slug="support-refund-policy",
            domain="support_replies",
            title="Swanvik Home & Kitchen Return Policy",
            body="30-day full refund for damaged items via StoreOps; human approval required.",
        ),
        KBArticleRecord(
            slug="weekly-kpi-baseline",
            domain="weekly_reporting",
            title="Swanvik Ops Weekly KPI Targets",
            body="Target SLA < 2h response, > 95% CSAT, and 100% approval coverage on writes.",
        ),
    ]
    with session_scope(session_factory) as session:
        for art in articles:
            if session.get(KBArticleRecord, art.slug) is None:
                session.add(art)


def bootstrap(settings: Settings) -> None:
    run_migrations(settings.database_url_admin)
    admin_engine = build_engine(settings.database_url_admin)
    try:
        ensure_postgres_app_role(admin_engine, settings.postgres_app_password.get_secret_value())
        factory = build_session_factory(admin_engine)
        seed_kb(factory)
    finally:
        admin_engine.dispose()
