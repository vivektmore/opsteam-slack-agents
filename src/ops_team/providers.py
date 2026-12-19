"""Pluggable Claude providers (FakeClaudeProvider and AnthropicClaudeProvider)."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Protocol

import httpx

from ops_team.config import Settings
from ops_team.errors import ProviderError
from ops_team.models import AgentName, SpecialistProposal

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ORDER_RE = re.compile(r"ORD-\d+", re.IGNORECASE)

# Approximate Sonnet-class token pricing (USD per 1M tokens)
INPUT_RATE_PER_M = Decimal("3.00")
OUTPUT_RATE_PER_M = Decimal("15.00")


def estimate_cost_usd(input_tokens: int, output_tokens: int) -> Decimal:
    cost = (Decimal(input_tokens) * INPUT_RATE_PER_M / Decimal("1000000")) + (
        Decimal(output_tokens) * OUTPUT_RATE_PER_M / Decimal("1000000")
    )
    return cost.quantize(Decimal("0.000001"))


class ClaudeProvider(Protocol):
    model_name: str

    def route(self, text: str, skill_text: str) -> tuple[AgentName, int, int]: ...

    def run_specialist(
        self,
        agent_name: AgentName,
        text: str,
        skill_text: str,
        kb_context: str,
    ) -> SpecialistProposal: ...


class FakeClaudeProvider:
    """Deterministic zero-key multi-agent provider for tests, evals, and local runs."""

    model_name = "fake-claude-sonnet-4"

    def route(self, text: str, skill_text: str) -> tuple[AgentName, int, int]:
        lower = text.lower()
        if any(k in lower for k in ("weekly", "kpi", "digest", "metrics", "report", "summary")):
            return ("weekly_reporting", 90, 20)
        if any(
            k in lower
            for k in ("refund", "order", "return", "damaged", "support", "warranty", "ticket")
        ):
            return ("support_replies", 95, 22)
        return ("sales_followup", 88, 20)

    def run_specialist(
        self,
        agent_name: AgentName,
        text: str,
        skill_text: str,
        kb_context: str,
    ) -> SpecialistProposal:
        lower = text.lower()
        email_match = _EMAIL_RE.search(text)
        recipient = email_match.group(0) if email_match else "prospect@northstar.example.com"
        order_match = _ORDER_RE.search(text)
        order_id = order_match.group(0).upper() if order_match else "ORD-1042"

        if agent_name == "sales_followup":
            if any(k in lower for k in ("send", "email", "follow up", "follow-up", "outreach")):
                return SpecialistProposal(
                    reply_text=(
                        f"Drafted sales follow-up email to {recipient} referencing Swanvik Group "
                        "service packages. Awaiting human approval before sending."
                    ),
                    tool_name="send_customer_email",
                    tool_args={
                        "to": recipient,
                        "subject": "Following up from Swanvik Group",
                        "body": f"Hello, following up on your inquiry. Context: {kb_context[:140]}",
                    },
                    input_tokens=210,
                    output_tokens=110,
                )
            return SpecialistProposal(
                reply_text=f"Sales KB summary: {kb_context}",
                tool_name=None,
                input_tokens=160,
                output_tokens=75,
            )

        if agent_name == "support_replies":
            if "refund" in lower:
                return SpecialistProposal(
                    reply_text=(
                        f"Prepared StoreOps refund for {order_id} per Swanvik return policy. "
                        "Awaiting human approval before executing."
                    ),
                    tool_name="issue_storeops_refund",
                    tool_args={"order_id": order_id, "reason": "Customer requested refund"},
                    input_tokens=240,
                    output_tokens=115,
                )
            if any(k in lower for k in ("send", "reply to", "email customer")):
                return SpecialistProposal(
                    reply_text=(
                        f"Drafted support reply to {recipient}. Awaiting human approval to send."
                    ),
                    tool_name="send_customer_email",
                    tool_args={
                        "to": recipient,
                        "subject": f"Swanvik Support Update ({order_id})",
                        "body": f"Update regarding {order_id}: {kb_context[:140]}",
                    },
                    input_tokens=220,
                    output_tokens=105,
                )
            return SpecialistProposal(
                reply_text=f"Support policy answer: {kb_context}",
                tool_name=None,
                input_tokens=170,
                output_tokens=80,
            )

        # weekly_reporting
        if any(k in lower for k in ("post", "publish", "broadcast", "send digest", "share")):
            return SpecialistProposal(
                reply_text=(
                    "Prepared weekly operations digest for #leadership. "
                    "Awaiting human approval before posting."
                ),
                tool_name="post_weekly_digest",
                tool_args={
                    "channel": "#leadership",
                    "digest_text": f"Weekly Swanvik Ops Digest: {kb_context[:160]}",
                },
                input_tokens=260,
                output_tokens=130,
            )
        return SpecialistProposal(
            reply_text=f"Weekly metrics snapshot (read-only): {kb_context}",
            tool_name=None,
            input_tokens=180,
            output_tokens=90,
        )


class AnthropicClaudeProvider:
    """Anthropic Messages API provider for live Claude runs."""

    def __init__(self, settings: Settings) -> None:
        api_key = settings.anthropic_api_key.get_secret_value()
        if not api_key:
            raise ProviderError("ANTHROPIC_API_KEY is required when PROVIDER=anthropic")
        self._api_key = api_key
        self.model_name = settings.anthropic_model

    def _call_json(self, system: str, user: str) -> tuple[dict[str, object], int, int]:
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": self.model_name,
            "max_tokens": 512,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(
                    "https://api.anthropic.com/v1/messages", json=payload, headers=headers
                )
                resp.raise_for_status()
                body = resp.json()
            text = body["content"][0]["text"]
            usage = body.get("usage", {})
            return (
                json.loads(text),
                int(usage.get("input_tokens", 0)),
                int(usage.get("output_tokens", 0)),
            )
        except Exception as exc:
            raise ProviderError(f"Anthropic API call failed: {exc}") from exc

    def route(self, text: str, skill_text: str) -> tuple[AgentName, int, int]:
        data, in_tok, out_tok = self._call_json(
            f"{skill_text}\n"
            'Return JSON: {"agent": "sales_followup|support_replies|weekly_reporting"}',
            text,
        )
        raw = str(data.get("agent", "sales_followup"))
        if raw not in {"sales_followup", "support_replies", "weekly_reporting"}:
            raw = "sales_followup"
        return (raw, in_tok, out_tok)  # type: ignore[return-value]

    def run_specialist(
        self,
        agent_name: AgentName,
        text: str,
        skill_text: str,
        kb_context: str,
    ) -> SpecialistProposal:
        data, in_tok, out_tok = self._call_json(
            f"{skill_text}\nKB Context: {kb_context}\n"
            "Return JSON matching SpecialistProposal (reply_text, tool_name, tool_args).",
            text,
        )
        data["input_tokens"] = in_tok
        data["output_tokens"] = out_tok
        return SpecialistProposal.model_validate(data)


def build_provider(settings: Settings) -> ClaudeProvider:
    if settings.provider == "anthropic":
        return AnthropicClaudeProvider(settings)
    return FakeClaudeProvider()
