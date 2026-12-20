from __future__ import annotations

import pytest
from sqlalchemy.orm import Session, sessionmaker

from ops_team.errors import NotFoundError, ValidationError
from ops_team.models import ApprovalDecisionRequest, TeamMessageRequest
from ops_team.orchestrator import OpsTeamOrchestrator, configure_logging
from ops_team.providers import FakeClaudeProvider
from ops_team.slack_transport import SimulatorSlackTransport


def test_routing_approvals_costs_and_traces(session_factory: sessionmaker[Session]) -> None:
    configure_logging("INFO")
    slack = SimulatorSlackTransport()
    orch = OpsTeamOrchestrator(
        session_factory=session_factory,
        provider=FakeClaudeProvider(),
        slack=slack,
    )

    # Read-only -> completed immediately
    ro = orch.handle_message(
        TeamMessageRequest(request_id="o-1", text="What are our weekly KPI targets?")
    )
    assert ro.routed_to == "weekly_reporting"
    assert ro.status == "completed"

    # Mutating -> pending_approval + idempotent replay
    req = TeamMessageRequest(request_id="o-2", text="Refund order ORD-1042 please")
    p1 = orch.handle_message(req)
    p2 = orch.handle_message(req)
    assert p1.status == "pending_approval"
    assert p1.approval_id == p2.approval_id
    assert p1.approval_id is not None

    # Approve once, second decision fails
    dec = orch.decide_approval(
        p1.approval_id,
        ApprovalDecisionRequest(decision="approve", decided_by="mgr@swanvik.example.com"),
    )
    assert dec.status == "approved"
    assert "no external system is connected" in (dec.execution_result or "")
    with pytest.raises(ValidationError):
        orch.decide_approval(
            p1.approval_id,
            ApprovalDecisionRequest(decision="reject", decided_by="mgr@swanvik.example.com"),
        )
    with pytest.raises(NotFoundError):
        orch.decide_approval(
            9999,
            ApprovalDecisionRequest(decision="approve", decided_by="mgr@swanvik.example.com"),
        )

    costs = orch.get_cost_summary()
    assert "lead_router" in costs["by_agent"]
    assert "support_replies" in costs["by_agent"]
    assert len(orch.list_traces()) == 4
    assert len(orch.list_approvals()) == 1
    assert len(orch.list_kb()) == 3
