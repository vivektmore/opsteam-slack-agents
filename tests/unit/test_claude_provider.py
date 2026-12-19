"""The live Claude provider against a local stand-in for the API."""

from __future__ import annotations

import json
from typing import Any

import anthropic
import httpx2
import pytest

from ops_team.config import Settings
from ops_team.errors import ProviderError
from ops_team.providers import AnthropicClaudeProvider


def _provider(
    answer: object, *, status: int = 200, stop_reason: str = "end_turn"
) -> tuple[AnthropicClaudeProvider, list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        if status != 200:
            return httpx2.Response(
                status, json={"type": "error", "error": {"type": "api_error", "message": "no"}}
            )
        text = answer if isinstance(answer, str) else json.dumps(answer)
        content = [] if stop_reason == "refusal" else [{"type": "text", "text": text}]
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": content,
                "stop_reason": stop_reason,
                "stop_sequence": None,
                "usage": {"input_tokens": 321, "output_tokens": 45},
            },
        )

    client = anthropic.Anthropic(
        api_key="test-key",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handle)),
    )
    settings = Settings(provider="anthropic", anthropic_api_key="test-key")  # type: ignore[arg-type]
    return AnthropicClaudeProvider(settings, client=client), sent


def test_route_sends_a_schema_and_reads_the_choice() -> None:
    provider, sent = _provider({"agent": "support_replies"})
    assert provider.route("Where is my order?", "skill") == ("support_replies", 321, 45)
    assert sent[0]["model"] == "claude-sonnet-5-5"
    assert sent[0]["output_config"]["format"]["type"] == "json_schema"
    assert sent[0]["output_config"]["effort"] == "low"
    assert sent[0]["fallbacks"] == "default"
    # The person's text stays out of the system prompt.
    assert "Where is my order?" not in json.dumps(sent[0]["system"])


def test_specialist_action_becomes_a_tool_proposal() -> None:
    provider, _ = _provider(
        {
            "reply_text": "Refund proposed.",
            "action": {
                "tool_name": "issue_storeops_refund",
                "order_id": "ORD-1042",
                "reason": "Damaged",
            },
        }
    )
    proposal = provider.run_specialist("support_replies", "Refund it", "skill", "kb")
    assert proposal.tool_name == "issue_storeops_refund"
    assert proposal.tool_args == {"order_id": "ORD-1042", "reason": "Damaged"}
    assert (proposal.input_tokens, proposal.output_tokens) == (321, 45)


def test_specialist_answer_without_an_action_has_no_tool() -> None:
    provider, _ = _provider({"reply_text": "30 days.", "action": None})
    proposal = provider.run_specialist("support_replies", "Return window?", "skill", "kb")
    assert (proposal.tool_name, proposal.tool_args) == (None, {})


@pytest.mark.parametrize(
    ("answer", "status", "stop_reason"),
    [
        ({"agent": "ceo"}, 200, "end_turn"),
        ('{"agent": "supp', 200, "max_tokens"),
        ("", 200, "refusal"),
        ("", 401, "end_turn"),
        ("", 529, "end_turn"),
    ],
)
def test_unusable_answers_become_provider_errors(
    answer: object, status: int, stop_reason: str
) -> None:
    provider, _ = _provider(answer, status=status, stop_reason=stop_reason)
    with pytest.raises(ProviderError):
        provider.route("hello", "skill")
