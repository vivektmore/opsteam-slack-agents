"""Slack signature verification, Block Kit approval builder, and transport adapters."""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any, Protocol

import httpx

from ops_team.config import Settings
from ops_team.errors import ProviderError

SLACK_MAX_REQUEST_AGE_SECONDS = 300


def verify_slack_signature(
    *,
    signing_secret: str,
    timestamp: str,
    raw_body: bytes,
    signature: str,
    now: float | None = None,
) -> bool:
    """Check Slack's v0 HMAC and reject requests older than five minutes (replay guard)."""
    try:
        sent_at = int(timestamp)
    except ValueError:
        return False
    current = time.time() if now is None else now
    if abs(current - sent_at) > SLACK_MAX_REQUEST_AGE_SECONDS:
        return False
    basestring = f"v0:{timestamp}:{raw_body.decode('utf-8', errors='ignore')}".encode()
    digest = hmac.new(signing_secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    expected = f"v0={digest}"
    return hmac.compare_digest(expected, signature)


def build_approval_blocks(
    *,
    approval_id: int,
    agent_name: str,
    tool_name: str,
    summary: str,
) -> list[dict[str, Any]]:
    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Approval Required (#{approval_id})*\n"
                    f"Agent: `{agent_name}` | Tool: `{tool_name}`\n{summary}"
                ),
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Approve"},
                    "style": "primary",
                    "action_id": f"approve:{approval_id}",
                    "value": str(approval_id),
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Reject"},
                    "style": "danger",
                    "action_id": f"reject:{approval_id}",
                    "value": str(approval_id),
                },
            ],
        },
    ]


class SlackTransport(Protocol):
    def post_message(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]] | None = None
    ) -> None: ...


class SimulatorSlackTransport:
    """In-memory Slack transport for local workbench and CI tests."""

    def __init__(self) -> None:
        self.sent_messages: list[dict[str, Any]] = []

    def post_message(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]] | None = None
    ) -> None:
        self.sent_messages.append({"channel_id": channel_id, "text": text, "blocks": blocks or []})


class LiveSlackTransport:
    """Posts messages and Block Kit cards to Slack Web API."""

    def __init__(self, settings: Settings) -> None:
        token = settings.slack_bot_token.get_secret_value()
        if not token:
            raise ProviderError("SLACK_BOT_TOKEN is required when SLACK_TRANSPORT=live")
        self._token = token

    def post_message(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]] | None = None
    ) -> None:
        payload: dict[str, Any] = {"channel": channel_id, "text": text}
        if blocks:
            payload["blocks"] = blocks
        headers = {"Authorization": f"Bearer {self._token}"}
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(
                    "https://slack.com/api/chat.postMessage", json=payload, headers=headers
                )
                resp.raise_for_status()
                body = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError(f"Slack postMessage failed: {type(exc).__name__}") from exc
        # Slack reports most failures as HTTP 200 with ok=false.
        if not body.get("ok", False):
            raise ProviderError(f"Slack postMessage failed: {body.get('error', 'unknown_error')}")


def build_slack_transport(settings: Settings) -> SlackTransport:
    if settings.slack_transport == "live":
        return LiveSlackTransport(settings)
    return SimulatorSlackTransport()
