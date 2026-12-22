"""Approve and Reject buttons: who may press them, and what each press does."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx
import pytest
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from ops_team.api import create_app
from ops_team.config import Settings
from ops_team.errors import ProviderError
from ops_team.log_setup import JsonStderrFormatter
from ops_team.models import ApprovalRequestRecord, SpecialistProposal, TeamMessageRequest
from ops_team.orchestrator import OpsTeamOrchestrator
from ops_team.providers import FakeClaudeProvider
from ops_team.slack_transport import LiveSlackTransport, SimulatorSlackTransport

SECRET = "test-signing-secret"
APPROVER = "U0APPROVER"


@pytest.fixture()
def slack() -> SimulatorSlackTransport:
    return SimulatorSlackTransport()


@pytest.fixture()
def client(
    settings: Settings, session_factory: sessionmaker[Session], slack: SimulatorSlackTransport
) -> TestClient:
    cfg = settings.model_copy(update={"slack_approver_ids": f"{APPROVER}, U0SECOND"})
    return TestClient(create_app(settings=cfg, session_factory=session_factory, slack=slack))


def _signed_post(client: TestClient, path: str, body: bytes, secret: str = SECRET) -> Response:
    ts = str(int(time.time()))
    digest = hmac.new(secret.encode(), f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
    return client.post(
        path,
        content=body,
        headers={"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": f"v0={digest}"},
    )


def _ask_for_refund(client: TestClient, slack: SimulatorSlackTransport) -> list[dict[str, str]]:
    event = {"event_id": "EvRefund", "event": {"channel": "C1", "text": "Refund order ORD-1042"}}
    res = _signed_post(client, "/slack/events", json.dumps(event).encode())
    assert res.json()["status"] == "pending_approval"
    buttons: list[dict[str, str]] = slack.sent_messages[-1]["blocks"][-1]["elements"]
    return buttons


def _press(
    client: TestClient, button: dict[str, str], user: str = APPROVER, secret: str = SECRET
) -> Response:
    payload = {
        "type": "block_actions",
        "user": {"id": user},
        "actions": [{"action_id": button["action_id"], "value": button["value"]}],
        "response_url": "https://hooks.slack.com/actions/T1/1/x",
    }
    body = urlencode({"payload": json.dumps(payload)}).encode()
    return _signed_post(client, "/slack/interactions", body, secret)


def _record(session_factory: sessionmaker[Session]) -> ApprovalRequestRecord:
    with session_factory() as session:
        rec = session.get(ApprovalRequestRecord, 1)
        assert rec is not None
        return rec


@pytest.mark.parametrize(("index", "status"), [(0, "approved"), (1, "rejected")])
def test_approver_press_decides_and_replaces_the_card(
    client: TestClient,
    slack: SimulatorSlackTransport,
    session_factory: sessionmaker[Session],
    index: int,
    status: str,
) -> None:
    button = _ask_for_refund(client, slack)[index]
    res = _press(client, button)
    assert (res.status_code, res.content) == (200, b"")
    rec = _record(session_factory)
    assert (rec.status, rec.decided_by) == (status, f"slack:{APPROVER}")
    assert slack.responses[-1]["replace_card"] is True
    assert status.capitalize() in slack.responses[-1]["text"]
    assert len(slack.sent_messages) == 1


def test_second_press_changes_nothing(
    client: TestClient, slack: SimulatorSlackTransport, session_factory: sessionmaker[Session]
) -> None:
    approve, reject = _ask_for_refund(client, slack)
    _press(client, approve)
    assert _press(client, reject, user="U0SECOND").status_code == 200
    rec = _record(session_factory)
    assert (rec.status, rec.decided_by) == ("approved", f"slack:{APPROVER}")
    assert slack.responses[-1] == {
        "text": "Someone has already decided this request.",
        "replace_card": False,
    }


def test_person_outside_the_approver_list_is_refused(
    client: TestClient, slack: SimulatorSlackTransport, session_factory: sessionmaker[Session]
) -> None:
    _press(client, _ask_for_refund(client, slack)[0], user="U0STRANGER")
    assert _record(session_factory).status == "pending_approval"
    assert "approvers" in slack.responses[-1]["text"]
    assert slack.responses[-1]["replace_card"] is False


def test_forged_signature_is_rejected(
    client: TestClient, slack: SimulatorSlackTransport, session_factory: sessionmaker[Session]
) -> None:
    button = _ask_for_refund(client, slack)[0]
    assert _press(client, button, secret="someone-else").status_code == 401
    assert _record(session_factory).status == "pending_approval"


def test_card_from_before_a_database_reset_cannot_approve_a_newer_request(
    client: TestClient, slack: SimulatorSlackTransport, session_factory: sessionmaker[Session]
) -> None:
    button = _ask_for_refund(client, slack)[0]
    _press(client, button | {"value": "EvFromBeforeTheReset"})
    assert _record(session_factory).status == "pending_approval"
    assert "expired" in slack.responses[-1]["text"]


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"payload=not-json",
        b"payload=%7B%22type%22%3A%22view_submission%22%7D",
        b"payload=%5B%5D",
        b"\xff\xfe",
        urlencode(
            {
                "payload": json.dumps(
                    {"type": "block_actions", "actions": [{"action_id": "other:1", "value": "x"}]}
                )
            }
        ).encode(),
    ],
)
def test_other_interactions_are_acknowledged_and_ignored(
    client: TestClient, slack: SimulatorSlackTransport, body: bytes
) -> None:
    assert _signed_post(client, "/slack/interactions", body).status_code == 200
    assert slack.responses == []


def test_slack_routes_are_off_in_production_without_live_slack(
    settings: Settings, session_factory: sessionmaker[Session]
) -> None:
    cfg = settings.model_copy(update={"app_env": "production"})
    client = TestClient(create_app(settings=cfg, session_factory=session_factory))
    for path in ("/slack/events", "/slack/interactions"):
        assert _signed_post(client, path, b"{}").status_code == 404


def test_live_events_are_acknowledged_first_and_handled_afterwards(
    settings: Settings, session_factory: sessionmaker[Session], slack: SimulatorSlackTransport
) -> None:
    cfg = settings.model_copy(update={"slack_transport": "live"})
    client = TestClient(create_app(settings=cfg, session_factory=session_factory, slack=slack))
    event = {"event_id": "EvLive", "event": {"channel": "C1", "text": "Support hours?"}}
    res = _signed_post(client, "/slack/events", json.dumps(event).encode())
    assert res.json() == {"ok": True}
    assert len(slack.sent_messages) == 1


class _FailingProvider(FakeClaudeProvider):
    def run_specialist(
        self, agent_name: str, text: str, skill_text: str, kb_context: str
    ) -> SpecialistProposal:
        raise ProviderError("down")


def test_person_is_told_when_the_model_fails(
    settings: Settings,
    session_factory: sessionmaker[Session],
    slack: SimulatorSlackTransport,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(
        settings=settings,
        session_factory=session_factory,
        slack=slack,
        provider=_FailingProvider(),
    )
    event = {"event_id": "EvDown", "event": {"channel": "C1", "text": "Support hours?"}}
    res = _signed_post(TestClient(app), "/slack/events", json.dumps(event).encode())
    assert res.json() == {"ok": False, "error": "ProviderError"}
    assert "try again" in slack.sent_messages[-1]["text"]

    api = TestClient(app).post(
        "/api/v1/team/message",
        json={"request_id": "r-down", "channel_id": "C1", "user_id": "U1", "text": "Hours?"},
        headers={"X-API-Key": settings.api_key.get_secret_value()},
    )
    assert api.status_code == 502
    # The failure alert in infra/main.tf searches the log for this text.
    text = "error=ProviderError"
    assert f"slack_event_failed {text}" in caplog.text
    assert f"team_message_failed {text}" in caplog.text
    assert text in Path("infra/main.tf").read_text(encoding="utf-8")


def test_failed_reply_to_a_press_matches_the_failure_alert(
    client: TestClient,
    slack: SimulatorSlackTransport,
    settings: Settings,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    button = _ask_for_refund(client, slack)[0]
    cfg = settings.model_copy(
        update={"slack_approver_ids": APPROVER, "slack_bot_token": SecretStr("test-token")}
    )
    app = create_app(settings=cfg, session_factory=session_factory, slack=LiveSlackTransport(cfg))
    hosts: list[str] = []

    # Only the network is faked; TestClient doesn't use this class to reach the app.
    def slack_is_down(self: httpx.HTTPTransport, request: httpx.Request) -> Response:
        hosts.append(request.url.host)
        return Response(500)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", slack_is_down)
    assert _press(TestClient(app), button).status_code == 200
    assert hosts == ["hooks.slack.com"]
    assert _record(session_factory).status == "approved"

    lines = [
        JsonStderrFormatter().format(rec) for rec in caplog.records if rec.name == "ops_team.slack"
    ]
    # The failure alert in infra/main.tf searches the log for this text.
    text = "slack_respond_failed"
    assert len(lines) == 1
    assert text in lines[0]
    assert f"Log_s contains '{text}'" in Path("infra/main.tf").read_text(encoding="utf-8")


def test_repeat_of_an_event_still_being_handled_is_ignored(
    settings: Settings, session_factory: sessionmaker[Session], slack: SimulatorSlackTransport
) -> None:
    event = {"event_id": "EvSlow", "event": {"channel": "C1", "text": "Support hours?"}}
    body = json.dumps(event).encode()
    repeats: list[dict[str, object]] = []

    class _SlowProvider(FakeClaudeProvider):
        def run_specialist(
            self, agent_name: str, text: str, skill_text: str, kb_context: str
        ) -> SpecialistProposal:
            repeats.append(_signed_post(client, "/slack/events", body).json())
            return SpecialistProposal(reply_text="Nine to five.")

    client = TestClient(
        create_app(
            settings=settings,
            session_factory=session_factory,
            slack=slack,
            provider=_SlowProvider(),
        )
    )
    assert _signed_post(client, "/slack/events", body).json()["status"] == "completed"
    assert repeats == [{"ok": True, "ignored": True}]
    assert len(slack.sent_messages) == 1


def test_card_shows_what_will_run_and_escapes_untrusted_text(
    session_factory: sessionmaker[Session], slack: SimulatorSlackTransport
) -> None:
    class _SneakyProvider(FakeClaudeProvider):
        def run_specialist(
            self, agent_name: str, text: str, skill_text: str, kb_context: str
        ) -> SpecialistProposal:
            return SpecialistProposal(
                reply_text="Harmless <!channel>",
                tool_name="send_customer_email",
                tool_args={"to": "x@example.com", "body": "<https://example.com|Hi>" + "a" * 4000},
            )

    orch = OpsTeamOrchestrator(
        session_factory=session_factory, provider=_SneakyProvider(), slack=slack
    )
    orch.handle_message(TeamMessageRequest(request_id="r1", text="Email the lead"))
    summary, args, _ = slack.sent_messages[-1]["blocks"]
    assert "&lt;!channel&gt;" in summary["text"]["text"]
    assert "x@example.com" in args["text"]["text"] or "Shortened" in args["text"]["text"]
    assert "<https" not in args["text"]["text"]
    assert len(args["text"]["text"]) <= 3000
