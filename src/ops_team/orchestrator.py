"""Multi-agent lead router, specialist execution, approval gate, and cost/trace ledger."""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ops_team.db import session_scope
from ops_team.errors import NotFoundError, ValidationError
from ops_team.log_setup import JsonStderrFormatter as JsonStderrFormatter
from ops_team.log_setup import configure_logging as configure_logging
from ops_team.models import (
    AgentTraceRecord,
    ApprovalDecisionRequest,
    ApprovalOutcome,
    ApprovalRequestRecord,
    KBArticleRecord,
    TeamMessageOutcome,
    TeamMessageRequest,
)
from ops_team.providers import ClaudeProvider, estimate_cost_usd
from ops_team.skills import is_tool_allowed, load_skill_text, requires_human_approval
from ops_team.slack_transport import SlackTransport, build_approval_blocks

logger = logging.getLogger("ops_team")


class OpsTeamOrchestrator:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        provider: ClaudeProvider,
        slack: SlackTransport,
    ) -> None:
        self._session_factory = session_factory
        self._provider = provider
        self._slack = slack

    def _lookup_kb(self, session: Session, domain: str) -> str:
        rows = session.scalars(
            select(KBArticleRecord).where(KBArticleRecord.domain == domain)
        ).all()
        if not rows:
            return "No KB articles found for this domain."
        return " | ".join(f"{r.title}: {r.body}" for r in rows)

    def handle_message(self, req: TeamMessageRequest) -> TeamMessageOutcome:
        with session_scope(self._session_factory) as session:
            existing_approval = session.scalar(
                select(ApprovalRequestRecord).where(
                    ApprovalRequestRecord.request_id == req.request_id
                )
            )
            if existing_approval is not None:
                blocks = build_approval_blocks(
                    approval_id=existing_approval.id,
                    agent_name=existing_approval.agent_name,
                    tool_name=existing_approval.tool_name,
                    summary=existing_approval.summary,
                    request_id=existing_approval.request_id,
                    tool_args=json.loads(existing_approval.tool_args_json),
                )
                return TeamMessageOutcome(
                    request_id=req.request_id,
                    channel_id=req.channel_id,
                    routed_to=existing_approval.agent_name,
                    status="pending_approval",
                    reply_text=existing_approval.summary,
                    approval_id=existing_approval.id,
                    proposed_tool=existing_approval.tool_name,
                    slack_blocks=blocks,
                )

            # A replayed request (e.g. a Slack retry) must not run or post again.
            handled_by = session.scalar(
                select(AgentTraceRecord.agent_name).where(
                    AgentTraceRecord.request_id == req.request_id,
                    AgentTraceRecord.agent_name != "lead_router",
                )
            )
            if handled_by is not None:
                return TeamMessageOutcome(
                    request_id=req.request_id,
                    channel_id=req.channel_id,
                    routed_to=handled_by,
                    status="completed",
                    reply_text="Already handled.",
                )

            # Step 1: Lead router
            t0 = time.perf_counter()
            router_skill = load_skill_text("lead_router")
            specialist, r_in, r_out = self._provider.route(req.text, router_skill)
            r_ms = max(1, int((time.perf_counter() - t0) * 1000))
            session.add(
                AgentTraceRecord(
                    request_id=req.request_id,
                    channel_id=req.channel_id,
                    agent_name="lead_router",
                    model_name=self._provider.model_name,
                    input_tokens=r_in,
                    output_tokens=r_out,
                    estimated_cost_usd=estimate_cost_usd(r_in, r_out),
                    latency_ms=r_ms,
                    action_taken=f"route->{specialist}",
                    created_at=datetime.now(UTC),
                )
            )

            # Step 2: Specialist agent with shared KB context
            t1 = time.perf_counter()
            kb_context = self._lookup_kb(session, specialist)
            spec_skill = load_skill_text(specialist)
            proposal = self._provider.run_specialist(specialist, req.text, spec_skill, kb_context)
            s_ms = max(1, int((time.perf_counter() - t1) * 1000))

            tool_name = proposal.tool_name
            if tool_name is not None and not is_tool_allowed(specialist, tool_name):
                raise ValidationError(
                    f"Tool '{tool_name}' is not allowed for specialist '{specialist}'"
                )

            needs_approval = requires_human_approval(tool_name)
            action_label = f"propose:{tool_name}" if needs_approval else "reply_readonly"
            session.add(
                AgentTraceRecord(
                    request_id=req.request_id,
                    channel_id=req.channel_id,
                    agent_name=specialist,
                    model_name=self._provider.model_name,
                    input_tokens=proposal.input_tokens,
                    output_tokens=proposal.output_tokens,
                    estimated_cost_usd=estimate_cost_usd(
                        proposal.input_tokens, proposal.output_tokens
                    ),
                    latency_ms=s_ms,
                    action_taken=action_label,
                    created_at=datetime.now(UTC),
                )
            )

            if needs_approval and tool_name is not None:
                now = datetime.now(UTC)
                approval = ApprovalRequestRecord(
                    request_id=req.request_id,
                    channel_id=req.channel_id,
                    agent_name=specialist,
                    tool_name=tool_name,
                    tool_args_json=json.dumps(proposal.tool_args),
                    summary=proposal.reply_text,
                    status="pending_approval",
                    decided_by=None,
                    execution_result=None,
                    created_at=now,
                    updated_at=now,
                )
                session.add(approval)
                session.flush()
                blocks = build_approval_blocks(
                    approval_id=approval.id,
                    agent_name=specialist,
                    tool_name=tool_name,
                    summary=proposal.reply_text,
                    request_id=req.request_id,
                    tool_args=proposal.tool_args,
                )
                self._slack.post_message(req.channel_id, proposal.reply_text, blocks=blocks)
                logger.info(
                    "pending_approval id=%s agent=%s tool=%s", approval.id, specialist, tool_name
                )
                return TeamMessageOutcome(
                    request_id=req.request_id,
                    channel_id=req.channel_id,
                    routed_to=specialist,
                    status="pending_approval",
                    reply_text=proposal.reply_text,
                    approval_id=approval.id,
                    proposed_tool=tool_name,
                    slack_blocks=blocks,
                )

            self._slack.post_message(req.channel_id, proposal.reply_text)
            return TeamMessageOutcome(
                request_id=req.request_id,
                channel_id=req.channel_id,
                routed_to=specialist,
                status="completed",
                reply_text=proposal.reply_text,
            )

    def decide_approval(
        self,
        approval_id: int,
        req: ApprovalDecisionRequest,
        *,
        request_id: str | None = None,
        announce: bool = True,
    ) -> ApprovalOutcome:
        """Approve or reject once.

        `request_id` ties a Slack card to the request it was posted for: approval numbers start
        again when the database is recreated, so the number alone could match a newer request.
        `announce=False` is for callers that show the result themselves, such as the Slack card.
        """
        with session_scope(self._session_factory) as session:
            # Row lock so two concurrent decisions can't both execute the tool.
            rec = session.get(ApprovalRequestRecord, approval_id, with_for_update=True)
            if rec is None or (request_id is not None and rec.request_id != request_id):
                raise NotFoundError(f"Approval {approval_id} not found")
            if rec.status != "pending_approval":
                raise ValidationError(f"Approval {approval_id} already decided ({rec.status})")

            rec.decided_by = req.decided_by
            rec.updated_at = datetime.now(UTC)

            if req.decision == "reject":
                rec.status = "rejected"
                rec.execution_result = "Blocked by human reviewer."
            else:
                rec.status = "approved"
                args = json.loads(rec.tool_args_json)
                rec.execution_result = (
                    f"Recorded {rec.tool_name} with args={json.dumps(args, sort_keys=True)}; "
                    "no external system is connected."
                )

            if announce:
                self._slack.post_message(
                    rec.channel_id,
                    f"Approval #{rec.id} (`{rec.tool_name}`) {rec.status} by {req.decided_by}. "
                    f"{rec.execution_result}",
                )

            return ApprovalOutcome(
                approval_id=rec.id,
                request_id=rec.request_id,
                agent_name=rec.agent_name,
                tool_name=rec.tool_name,
                status=rec.status,
                decided_by=rec.decided_by,
                execution_result=rec.execution_result,
            )

    def list_approvals(self) -> list[dict[str, Any]]:
        with session_scope(self._session_factory) as session:
            rows = session.scalars(
                select(ApprovalRequestRecord).order_by(ApprovalRequestRecord.id.desc())
            ).all()
            return [
                {
                    "approval_id": r.id,
                    "request_id": r.request_id,
                    "channel_id": r.channel_id,
                    "agent_name": r.agent_name,
                    "tool_name": r.tool_name,
                    "tool_args": json.loads(r.tool_args_json),
                    "summary": r.summary,
                    "status": r.status,
                    "decided_by": r.decided_by,
                    "execution_result": r.execution_result,
                }
                for r in rows
            ]

    def list_traces(self) -> list[dict[str, Any]]:
        with session_scope(self._session_factory) as session:
            rows = session.scalars(
                select(AgentTraceRecord).order_by(AgentTraceRecord.id.desc())
            ).all()
            return [
                {
                    "id": r.id,
                    "request_id": r.request_id,
                    "agent_name": r.agent_name,
                    "model_name": r.model_name,
                    "input_tokens": r.input_tokens,
                    "output_tokens": r.output_tokens,
                    "estimated_cost_usd": f"{r.estimated_cost_usd:.6f}",
                    "latency_ms": r.latency_ms,
                    "action_taken": r.action_taken,
                }
                for r in rows
            ]

    def get_cost_summary(self) -> dict[str, Any]:
        with session_scope(self._session_factory) as session:
            rows = session.scalars(select(AgentTraceRecord)).all()
            by_agent: dict[str, dict[str, Any]] = {}
            total_cost = Decimal("0.000000")
            for r in rows:
                entry = by_agent.setdefault(
                    r.agent_name,
                    {"turns": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": Decimal("0")},
                )
                entry["turns"] += 1
                entry["input_tokens"] += r.input_tokens
                entry["output_tokens"] += r.output_tokens
                entry["cost_usd"] += r.estimated_cost_usd
                total_cost += r.estimated_cost_usd
            formatted = {
                k: {
                    "turns": v["turns"],
                    "input_tokens": v["input_tokens"],
                    "output_tokens": v["output_tokens"],
                    "cost_usd": f"{v['cost_usd']:.6f}",
                }
                for k, v in sorted(by_agent.items())
            }
            return {"total_cost_usd": f"{total_cost:.6f}", "by_agent": formatted}

    def list_kb(self) -> list[dict[str, str]]:
        with session_scope(self._session_factory) as session:
            rows = session.scalars(select(KBArticleRecord).order_by(KBArticleRecord.slug)).all()
            return [
                {"slug": r.slug, "domain": r.domain, "title": r.title, "body": r.body} for r in rows
            ]
