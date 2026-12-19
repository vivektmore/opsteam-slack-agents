from __future__ import annotations

import hashlib
import hmac

import pytest
from pydantic import ValidationError as PydanticValidationError

from ops_team.config import Settings
from ops_team.errors import ProviderError
from ops_team.providers import FakeClaudeProvider, build_provider, estimate_cost_usd
from ops_team.skills import is_tool_allowed, load_skill_text, requires_human_approval
from ops_team.slack_transport import (
    SimulatorSlackTransport,
    build_approval_blocks,
    build_slack_transport,
    verify_slack_signature,
)


def test_skills_and_tool_allowlists() -> None:
    assert "Lead Router" in load_skill_text("lead_router")
    assert load_skill_text("nonexistent_skill").startswith("# Skill:")
    assert is_tool_allowed("sales_followup", "send_customer_email") is True
    assert is_tool_allowed("sales_followup", "issue_storeops_refund") is False
    assert requires_human_approval("issue_storeops_refund") is True
    assert requires_human_approval("search_kb") is False
    assert requires_human_approval(None) is False


def test_slack_signature_and_blocks() -> None:
    secret = "my-secret"
    ts = "1766000000"
    body = b'{"type":"url_verification","challenge":"abc"}'
    sig = (
        "v0="
        + hmac.new(secret.encode(), f"v0:{ts}:{body.decode()}".encode(), hashlib.sha256).hexdigest()
    )
    now = 1766000100.0
    assert verify_slack_signature(
        signing_secret=secret, timestamp=ts, raw_body=body, signature=sig, now=now
    )
    assert not verify_slack_signature(
        signing_secret=secret, timestamp=ts, raw_body=body, signature="v0=bad", now=now
    )
    # A correctly signed request replayed six minutes later is rejected.
    assert not verify_slack_signature(
        signing_secret=secret, timestamp=ts, raw_body=body, signature=sig, now=now + 360
    )
    assert not verify_slack_signature(
        signing_secret=secret, timestamp="not-a-number", raw_body=body, signature=sig, now=now
    )

    blocks = build_approval_blocks(
        approval_id=1, agent_name="support_replies", tool_name="issue_storeops_refund", summary="ok"
    )
    assert len(blocks) == 2


def test_provider_and_transport_builders() -> None:
    assert isinstance(build_provider(Settings(provider="fake")), FakeClaudeProvider)
    with pytest.raises(PydanticValidationError, match="ANTHROPIC_API_KEY"):
        Settings(provider="anthropic")

    assert isinstance(
        build_slack_transport(Settings(slack_transport="simulator")), SimulatorSlackTransport
    )
    with pytest.raises(PydanticValidationError, match="SLACK_SIGNING_SECRET"):
        Settings(slack_transport="live", slack_bot_token="xoxb-test")

    assert str(estimate_cost_usd(1000, 1000)) == "0.018000"


def test_live_transport_raises_when_slack_answers_ok_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    from ops_team.slack_transport import LiveSlackTransport

    def fake_post(self: httpx.Client, url: str, **kwargs: object) -> httpx.Response:
        return httpx.Response(
            200,
            json={"ok": False, "error": "channel_not_found"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.Client, "post", fake_post)
    transport = LiveSlackTransport(
        Settings(
            slack_transport="live",
            slack_bot_token="xoxb-test",
            slack_signing_secret="s" * 32,
        )
    )
    with pytest.raises(ProviderError, match="channel_not_found"):
        transport.post_message("#ops", "hello")
