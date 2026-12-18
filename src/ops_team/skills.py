"""Versioned specialist skills loader and deterministic tool allowlists."""

from __future__ import annotations

from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent / "skills"

APPROVAL_REQUIRED_TOOLS: frozenset[str] = frozenset(
    {"send_customer_email", "issue_storeops_refund", "post_weekly_digest"}
)

AGENT_TOOL_ALLOWLIST: dict[str, frozenset[str]] = {
    "lead_router": frozenset(),
    "sales_followup": frozenset({"search_kb", "send_customer_email"}),
    "support_replies": frozenset({"search_kb", "issue_storeops_refund", "send_customer_email"}),
    "weekly_reporting": frozenset({"search_kb", "post_weekly_digest"}),
}


def load_skill_text(agent_name: str) -> str:
    path = SKILLS_DIR / f"{agent_name}.md"
    if not path.exists():
        return f"# Skill: {agent_name}"
    return path.read_text(encoding="utf-8")


def is_tool_allowed(agent_name: str, tool_name: str) -> bool:
    return tool_name in AGENT_TOOL_ALLOWLIST.get(agent_name, frozenset())


def requires_human_approval(tool_name: str | None) -> bool:
    return tool_name is not None and tool_name in APPROVAL_REQUIRED_TOOLS
