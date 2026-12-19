"""Slack signature verification, Block Kit approval builder, and transport adapters."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from urllib.parse import parse_qs

import httpx

from ops_team.config import Settings
from ops_team.errors import ProviderError

logger = logging.getLogger("ops_team.slack")

SLACK_MAX_REQUEST_AGE_SECONDS = 300
SLACK_RESPONSE_URL_PREFIX = "https://hooks.slack.com/"
# Slack refuses a section longer than 3000 characters.
MAX_SECTION_CHARS = 2900
_ACTION_ID_RE = re.compile(r"(approve|reject):(\d{1,18})")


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
    basestring = f"v0:{timestamp}:".encode() + raw_body
    digest = hmac.new(signing_secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    expected = f"v0={digest}"
    return hmac.compare_digest(expected.encode(), signature.encode())


def escape_mrkdwn(text: str) -> str:
    """Show text as typed, so it can't mention people, notify a channel or hide a link."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _section(text: str) -> dict[str, Any]:
    if len(text) > MAX_SECTION_CHARS:
        text = f"{text[:MAX_SECTION_CHARS]}\n_Shortened; the workbench shows all of it._"
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


def build_approval_blocks(
    *,
    approval_id: int,
    agent_name: str,
    tool_name: str,
    summary: str,
    request_id: str,
    tool_args: dict[str, Any],
) -> list[dict[str, Any]]:
    # The summary is the model's own wording; the arguments are what would actually run.
    args = "\n".join(f"*{k}:* {escape_mrkdwn(str(v))}" for k, v in sorted(tool_args.items()))
    return [
        _section(
            f"*Approval Required (#{approval_id})*\n"
            f"Agent: `{agent_name}` | Tool: `{tool_name}`\n{escape_mrkdwn(summary)}"
        ),
        _section(f"*What will run*\n{args or '_No arguments_'}"),
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Approve"},
                    "style": "primary",
                    "action_id": f"approve:{approval_id}",
                    "value": request_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Reject"},
                    "style": "danger",
                    "action_id": f"reject:{approval_id}",
                    "value": request_id,
                },
            ],
        },
    ]


@dataclass(frozen=True)
class ButtonClick:
    """A press on an approval card, already checked against Slack's signature."""

    decision: Literal["approve", "reject"]
    approval_id: int
    request_id: str
    user_id: str
    response_url: str


def parse_button_click(raw_body: bytes) -> ButtonClick | None:
    """Read Slack's form-encoded interaction; None when it isn't one of our approval buttons."""
    try:
        payload = json.loads(parse_qs(raw_body.decode("utf-8"))["payload"][0])
        if payload["type"] != "block_actions":
            return None
        action = payload["actions"][0]
        match = _ACTION_ID_RE.fullmatch(action["action_id"])
        if match is None:
            return None
        return ButtonClick(
            decision="approve" if match[1] == "approve" else "reject",
            approval_id=int(match[2]),
            request_id=str(action["value"]),
            user_id=str(payload["user"]["id"]),
            response_url=str(payload.get("response_url", "")),
        )
    except (KeyError, IndexError, TypeError, ValueError):
        return None


class SlackTransport(Protocol):
    def post_message(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]] | None = None
    ) -> None: ...

    def respond(self, response_url: str, text: str, *, replace_card: bool) -> None:
        """Replace the card that was clicked, or answer only the person who clicked."""
        ...


class SimulatorSlackTransport:
    """In-memory Slack transport for local workbench and CI tests."""

    def __init__(self) -> None:
        self.sent_messages: list[dict[str, Any]] = []
        self.responses: list[dict[str, Any]] = []

    def post_message(
        self, channel_id: str, text: str, blocks: list[dict[str, Any]] | None = None
    ) -> None:
        self.sent_messages.append({"channel_id": channel_id, "text": text, "blocks": blocks or []})

    def respond(self, response_url: str, text: str, *, replace_card: bool) -> None:
        self.responses.append({"text": text, "replace_card": replace_card})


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
        payload: dict[str, Any] = {"channel": channel_id, "text": escape_mrkdwn(text)}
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

    def respond(self, response_url: str, text: str, *, replace_card: bool) -> None:
        if not response_url.startswith(SLACK_RESPONSE_URL_PREFIX):
            logger.warning("slack_respond_skipped reason=unexpected_address")
            return
        payload: dict[str, Any] = {"text": text}
        if replace_card:
            # Without the buttons, so a decided card can't be pressed again.
            payload |= {"replace_original": True, "blocks": [_section(text)]}
        else:
            payload |= {"replace_original": False, "response_type": "ephemeral"}
        try:
            with httpx.Client(timeout=10.0) as client:
                client.post(response_url, json=payload).raise_for_status()
        except httpx.HTTPError as exc:
            # The decision is already stored; only the card's new text is missing.
            logger.warning("slack_respond_failed error=%s", type(exc).__name__)


def build_slack_transport(settings: Settings) -> SlackTransport:
    if settings.slack_transport == "live":
        return LiveSlackTransport(settings)
    return SimulatorSlackTransport()
