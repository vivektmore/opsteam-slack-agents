"""FastAPI HTTP API, Slack Events webhook, and Workbench UI."""

from __future__ import annotations

import hmac
import json
import logging
import threading
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response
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
from ops_team.slack_transport import (
    ButtonClick,
    SlackTransport,
    build_slack_transport,
    escape_mrkdwn,
    parse_button_click,
    verify_slack_signature,
)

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
    transport = slack or build_slack_transport(cfg)
    orch = OpsTeamOrchestrator(
        session_factory=session_factory,
        provider=provider or build_provider(cfg),
        slack=transport,
    )

    app = FastAPI(title="Swanvik Ops Team", version="1.0.0")

    def _require_key(x_api_key: str | None) -> None:
        if not x_api_key or not hmac.compare_digest(x_api_key, cfg.api_key.get_secret_value()):
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")

    async def _signed_slack_body(request: Request) -> bytes:
        if not cfg.slack_routes_enabled:
            raise HTTPException(status_code=404, detail="Not Found")
        raw_body = await request.body()
        if not verify_slack_signature(
            signing_secret=cfg.slack_signing_secret.get_secret_value(),
            timestamp=request.headers.get("x-slack-request-timestamp", ""),
            raw_body=raw_body,
            signature=request.headers.get("x-slack-signature", ""),
        ):
            raise HTTPException(status_code=401, detail="Invalid Slack signature")
        return raw_body

    # Slack sends an event again when the first answer is slow (a cold start), and the stored
    # trace only stops a repeat once the first run has finished.
    in_progress: set[str] = set()
    in_progress_lock = threading.Lock()

    def _handle_slack_message(req: TeamMessageRequest) -> dict[str, Any]:
        with in_progress_lock:
            if req.request_id in in_progress:
                return {"ok": True, "ignored": True}
            in_progress.add(req.request_id)
        try:
            outcome = orch.handle_message(req)
            return {"ok": True, "status": outcome.status, "routed_to": outcome.routed_to}
        except (ValidationError, ProviderError) as exc:
            logger.warning("slack_event_failed error=%s", type(exc).__name__)
            try:
                transport.post_message(
                    req.channel_id, "Sorry, I couldn't handle that request. Please try again."
                )
            except ProviderError:
                logger.warning("slack_failure_notice_not_sent")
            return {"ok": False, "error": type(exc).__name__}
        finally:
            with in_progress_lock:
                in_progress.discard(req.request_id)

    def _decide_from_click(click: ButtonClick) -> tuple[str, bool]:
        """Return the text to show and whether it replaces the card."""
        if click.user_id not in cfg.approver_ids:
            logger.warning("slack_approval_refused approval_id=%s", click.approval_id)
            return "You aren't on the list of approvers for this app.", False
        try:
            done = orch.decide_approval(
                click.approval_id,
                ApprovalDecisionRequest(
                    decision=click.decision, decided_by=f"slack:{click.user_id}"
                ),
                request_id=click.request_id,
                announce=False,
            )
        except NotFoundError:
            return "This request has expired and nothing was run. Please ask again.", True
        except ValidationError:
            return "Someone has already decided this request.", False
        logger.info(
            "slack_approval_decided approval_id=%s status=%s", done.approval_id, done.status
        )
        return (
            f"*{done.status.capitalize()}* by <@{click.user_id}>: request #{done.approval_id} "
            f"(`{done.tool_name}`)\n{escape_mrkdwn(done.execution_result or '')}",
            True,
        )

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
            "automation": "paused" if cfg.automation_paused else "on",
        }

    @app.post("/slack/events")
    async def slack_events(request: Request, background: BackgroundTasks) -> dict[str, Any]:
        raw_body = await _signed_slack_body(request)
        payload = json.loads(raw_body.decode("utf-8"))
        if payload.get("type") == "url_verification":
            return {"challenge": payload.get("challenge", "")}
        event = payload.get("event", {})
        # Ignore the bot's own posts and edits/joins so it never answers itself in a loop.
        if event.get("bot_id") or event.get("subtype"):
            return {"ok": True, "ignored": True}
        text = str(event.get("text", "")).strip()
        if not text:
            return {"ok": True}
        if cfg.automation_paused:
            # Kill switch: acknowledge so Slack doesn't retry, but run no agent and post nothing.
            return {"ok": True, "paused": True}
        message = TeamMessageRequest(
            request_id=str(payload.get("event_id", "slack-evt")),
            channel_id=str(event.get("channel", "#ops-desk")),
            text=text,
        )
        if cfg.slack_transport == "live":
            # Slack wants an answer within three seconds, less than two model calls take.
            background.add_task(_handle_slack_message, message)
            return {"ok": True}
        return await run_in_threadpool(_handle_slack_message, message)

    @app.post("/slack/interactions")
    async def slack_interactions(request: Request, background: BackgroundTasks) -> Response:
        """Approve and Reject buttons on the approval card."""
        click = parse_button_click(await _signed_slack_body(request))
        if click is not None:
            text, replace_card = await run_in_threadpool(_decide_from_click, click)
            background.add_task(
                transport.respond, click.response_url, text, replace_card=replace_card
            )
        # Slack shows the person an error for anything but an empty 200.
        return Response(status_code=200)

    @app.post("/api/v1/team/message", response_model=TeamMessageOutcome)
    def post_team_message(
        req: TeamMessageRequest,
        x_api_key: str | None = Header(default=None),
    ) -> TeamMessageOutcome:
        _require_key(x_api_key)
        if cfg.automation_paused:
            raise HTTPException(status_code=503, detail="The agents are paused; nothing was run")
        try:
            return orch.handle_message(req)
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ProviderError as exc:
            logger.warning("team_message_failed error=%s", type(exc).__name__)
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
            logger.warning("approval_decision_failed error=%s", type(exc).__name__)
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
