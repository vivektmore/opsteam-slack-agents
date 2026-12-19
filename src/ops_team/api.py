"""FastAPI HTTP API, Slack Events webhook, and Workbench UI."""

from __future__ import annotations

import hmac
import json
import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from ops_team.config import Settings
from ops_team.db import build_engine, build_session_factory
from ops_team.errors import NotFoundError, ProviderError, ValidationError
from ops_team.models import (
    ApprovalDecisionRequest,
    ApprovalOutcome,
    TeamMessageOutcome,
    TeamMessageRequest,
)
from ops_team.orchestrator import OpsTeamOrchestrator
from ops_team.providers import ClaudeProvider, build_provider
from ops_team.slack_transport import SlackTransport, build_slack_transport, verify_slack_signature

logger = logging.getLogger("ops_team.api")

STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"


def create_app(
    *,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    provider: ClaudeProvider | None = None,
    slack: SlackTransport | None = None,
) -> FastAPI:
    cfg = settings or Settings()
    if session_factory is None:
        engine = build_engine(cfg.database_url_app)
        session_factory = build_session_factory(engine)
    orch = OpsTeamOrchestrator(
        session_factory=session_factory,
        provider=provider or build_provider(cfg),
        slack=slack or build_slack_transport(cfg),
    )

    app = FastAPI(title="Swanvik Ops Team", version="0.1.0")

    def _require_key(x_api_key: str | None) -> None:
        if not x_api_key or not hmac.compare_digest(x_api_key, cfg.api_key.get_secret_value()):
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse(STATIC_INDEX.read_text(encoding="utf-8"))

    @app.get("/health", response_model=None)
    def health() -> dict[str, Any] | JSONResponse:
        try:
            with session_factory() as session:
                session.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse(
                status_code=503,
                content={"status": "unavailable", "service": "swanvik-ops-team"},
            )
        return {
            "status": "ok",
            "service": "swanvik-ops-team",
            "provider": cfg.provider,
            "slack_transport": cfg.slack_transport,
        }

    @app.post("/slack/events")
    async def slack_events(
        request: Request,
        x_slack_request_timestamp: str = Header(default=""),
        x_slack_signature: str = Header(default=""),
    ) -> dict[str, Any]:
        raw_body = await request.body()
        if not verify_slack_signature(
            signing_secret=cfg.slack_signing_secret.get_secret_value(),
            timestamp=x_slack_request_timestamp,
            raw_body=raw_body,
            signature=x_slack_signature,
        ):
            raise HTTPException(status_code=401, detail="Invalid Slack signature")
        payload = json.loads(raw_body.decode("utf-8"))
        if payload.get("type") == "url_verification":
            return {"challenge": payload.get("challenge", "")}
        event = payload.get("event", {})
        # Ignore the bot's own posts and edits/joins so it never answers itself in a loop.
        if event.get("bot_id") or event.get("subtype"):
            return {"ok": True, "ignored": True}
        text = str(event.get("text", "")).strip()
        if text:
            try:
                outcome = orch.handle_message(
                    TeamMessageRequest(
                        request_id=str(payload.get("event_id", "slack-evt")),
                        channel_id=str(event.get("channel", "#ops-desk")),
                        text=text,
                    )
                )
            except (ValidationError, ProviderError) as exc:
                # Answer 200 so Slack doesn't retry a request that will fail the same way.
                logger.warning("slack_event_failed error=%s", type(exc).__name__)
                return {"ok": False, "error": type(exc).__name__}
            return {"ok": True, "status": outcome.status, "routed_to": outcome.routed_to}
        return {"ok": True}

    @app.post("/api/v1/team/message", response_model=TeamMessageOutcome)
    def post_team_message(
        req: TeamMessageRequest,
        x_api_key: str | None = Header(default=None),
    ) -> TeamMessageOutcome:
        _require_key(x_api_key)
        try:
            return orch.handle_message(req)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ProviderError as exc:
            raise HTTPException(status_code=502, detail="Upstream provider failed") from exc

    @app.post("/api/v1/approvals/{approval_id}/decide", response_model=ApprovalOutcome)
    def decide_approval(
        approval_id: int,
        req: ApprovalDecisionRequest,
        x_api_key: str | None = Header(default=None),
    ) -> ApprovalOutcome:
        _require_key(x_api_key)
        try:
            return orch.decide_approval(approval_id, req)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ProviderError as exc:
            raise HTTPException(status_code=502, detail="Upstream provider failed") from exc

    @app.get("/api/v1/approvals")
    def list_approvals(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        _require_key(x_api_key)
        return {"approvals": orch.list_approvals()}

    @app.get("/api/v1/traces")
    def list_traces(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        _require_key(x_api_key)
        return {"traces": orch.list_traces()}

    @app.get("/api/v1/costs")
    def get_costs(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        _require_key(x_api_key)
        return orch.get_cost_summary()

    @app.get("/api/v1/kb")
    def list_kb(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        _require_key(x_api_key)
        return {"articles": orch.list_kb()}

    return app
