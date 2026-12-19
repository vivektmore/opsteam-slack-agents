"""Pluggable Claude providers (FakeClaudeProvider and AnthropicClaudeProvider)."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal, Protocol

import anthropic
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from ops_team.config import Settings
from ops_team.errors import ProviderError
from ops_team.models import AgentName, SpecialistProposal

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ORDER_RE = re.compile(r"ORD-\d+", re.IGNORECASE)

# Claude Sonnet 5.5 list prices (USD per 1M tokens); change them with ANTHROPIC_MODEL.
INPUT_RATE_PER_M = Decimal("2.00")
OUTPUT_RATE_PER_M = Decimal("10.00")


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

    model_name = "fake-claude-sonnet"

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


class _RouteChoice(BaseModel):
    agent: Literal["sales_followup", "support_replies", "weekly_reporting"]


class _SendCustomerEmail(BaseModel):
    tool_name: Literal["send_customer_email"]
    to: str
    subject: str
    body: str


class _IssueStoreopsRefund(BaseModel):
    tool_name: Literal["issue_storeops_refund"]
    order_id: str
    reason: str


class _PostWeeklyDigest(BaseModel):
    tool_name: Literal["post_weekly_digest"]
    channel: str
    digest_text: str


class _SpecialistAnswer(BaseModel):
    reply_text: str
    action: _SendCustomerEmail | _IssueStoreopsRefund | _PostWeeklyDigest | None


class AnthropicClaudeProvider:
    """Claude Messages API with structured outputs, so every answer fits a schema."""

    def __init__(self, settings: Settings, client: anthropic.Anthropic | None = None) -> None:
        api_key = settings.anthropic_api_key.get_secret_value()
        if not api_key:
            raise ProviderError("ANTHROPIC_API_KEY is required when PROVIDER=anthropic")
        # The SDK retries rate limits, timeouts and server errors itself.
        self._client = client or anthropic.Anthropic(api_key=api_key, timeout=30.0, max_retries=2)
        self.model_name = settings.anthropic_model

    def _ask[T: BaseModel](self, system: str, user: str, schema: type[T]) -> tuple[T, int, int]:
        try:
            message = self._client.beta.messages.parse(
                model=self.model_name,
                max_tokens=4096,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=schema,
                output_config={"effort": "low"},
                # A request the model declines runs again on the model Anthropic suggests for it.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except (anthropic.APIError, PydanticValidationError) as exc:
            raise ProviderError(f"Claude call failed: {type(exc).__name__}") from exc
        if message.parsed_output is None:
            raise ProviderError(f"Claude gave no usable answer: {message.stop_reason}")
        return message.parsed_output, message.usage.input_tokens, message.usage.output_tokens

    def route(self, text: str, skill_text: str) -> tuple[AgentName, int, int]:
        choice, in_tok, out_tok = self._ask(skill_text, text, _RouteChoice)
        return choice.agent, in_tok, out_tok

    def run_specialist(
        self,
        agent_name: AgentName,
        text: str,
        skill_text: str,
        kb_context: str,
    ) -> SpecialistProposal:
        answer, in_tok, out_tok = self._ask(
            f"{skill_text}\n"
            f"Knowledge base articles (search_kb has already run): {kb_context}\n"
            "Set `action` only when the request asks for one of your tools to be used; otherwise "
            "leave it null and answer in `reply_text`. An action waits for a person's approval, "
            "so `reply_text` says what is proposed, never that it is done.",
            text,
            _SpecialistAnswer,
        )
        args = answer.action.model_dump() if answer.action else {}
        return SpecialistProposal(
            reply_text=answer.reply_text,
            tool_name=args.pop("tool_name", None),
            tool_args=args,
            input_tokens=in_tok,
            output_tokens=out_tok,
        )


def build_provider(settings: Settings) -> ClaudeProvider:
    if settings.provider == "anthropic":
        return AnthropicClaudeProvider(settings)
    return FakeClaudeProvider()
