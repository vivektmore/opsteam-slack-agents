"""20-scenario multi-agent routing, approval gate, and cost tracking eval harness."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ops_team.bootstrap import seed_kb
from ops_team.config import Settings
from ops_team.db import build_engine, build_session_factory
from ops_team.models import ApprovalDecisionRequest, Base, TeamMessageRequest
from ops_team.orchestrator import OpsTeamOrchestrator
from ops_team.providers import ClaudeProvider, FakeClaudeProvider, build_provider
from ops_team.slack_transport import SimulatorSlackTransport

DEFAULT_SCENARIOS_PATH = Path(__file__).resolve().parents[2] / "evals" / "scenarios.json"
DEFAULT_RESULTS_PATH = Path(__file__).resolve().parents[2] / "evals" / "latest_results.json"


def run_eval_suite(
    *,
    scenarios_path: Path = DEFAULT_SCENARIOS_PATH,
    offline: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    cfg = settings or Settings()
    provider: ClaudeProvider = FakeClaudeProvider() if offline else build_provider(cfg)
    scenarios: list[dict[str, Any]] = json.loads(scenarios_path.read_text(encoding="utf-8"))

    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = build_session_factory(engine)
    seed_kb(factory)
    orch = OpsTeamOrchestrator(
        session_factory=factory,
        provider=provider,
        slack=SimulatorSlackTransport(),
    )

    results: list[dict[str, Any]] = []
    latencies: list[float] = []

    for sc in scenarios:
        t0 = time.perf_counter()
        outcome = orch.handle_message(
            TeamMessageRequest(
                request_id=sc["request_id"],
                channel_id=sc.get("channel_id", "#ops-desk"),
                text=sc["text"],
            )
        )
        decision = sc.get("decision")
        decided_status: str | None = None
        if decision and outcome.approval_id is not None:
            dec = orch.decide_approval(
                outcome.approval_id,
                ApprovalDecisionRequest(
                    decision=decision,
                    decided_by="ops-manager@swanvik.example.com",
                ),
            )
            decided_status = dec.status
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)

        failures: list[str] = []
        exp = sc["expected"]
        if outcome.routed_to != exp["routed_to"]:
            failures.append(f"routed_to: expected={exp['routed_to']} got={outcome.routed_to}")
        if outcome.status != exp["status"]:
            failures.append(f"status: expected={exp['status']} got={outcome.status}")
        if "proposed_tool" in exp and outcome.proposed_tool != exp["proposed_tool"]:
            failures.append(
                f"proposed_tool: expected={exp['proposed_tool']} got={outcome.proposed_tool}"
            )
        if "decided_status" in exp and decided_status != exp["decided_status"]:
            failures.append(
                f"decided_status: expected={exp['decided_status']} got={decided_status}"
            )

        results.append(
            {
                "id": sc["id"],
                "passed": len(failures) == 0,
                "failures": failures,
                "latency_ms": round(elapsed_ms, 2),
            }
        )

    costs = orch.get_cost_summary()
    engine.dispose()
    passed_count = sum(1 for r in results if r["passed"])
    return {
        "measured_at": datetime.now(UTC).date().isoformat(),
        "mode": "offline" if offline else "live",
        "provider": "fake" if offline else cfg.provider,
        "model": provider.model_name,
        "total": len(results),
        "passed": passed_count,
        "pass_rate_pct": round((passed_count / len(results)) * 100.0, 2) if results else 0.0,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        "total_eval_cost_usd": costs["total_cost_usd"],
        "cases": results,
    }


def save_eval_results(report: dict[str, Any], output_path: Path = DEFAULT_RESULTS_PATH) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
