# Design Spec — Swanvik Ops Team (`opsteam-slack-agents`)

- **Status:** Accepted
- **Date:** 2026-12-18
- **Client:** Swanvik Group

## 1. Problem Statement
Operations leads want an AI agent team inside Slack that routes sales, support, and weekly reporting requests to focused specialists while guaranteeing no customer email, refund, or company-wide digest is sent without explicit human approval.

## 2. Approaches Evaluated
1. **Approach A (Selected): Explicit Python Lead-Router + 3 Specialist Agents (`skills/*.md`) + Deterministic Approval Gate + Postgres Cost/Trace Ledger + Simulator/Live Slack Transport.**
   - Clean, auditable multi-agent orchestration with strict per-agent tool allowlists and zero-key CI verification.
2. **Approach B: Heavy third-party multi-agent framework (CrewAI/AutoGen).**
   - Obscures approval state transitions and adds heavyweight dependencies.
3. **Approach C: Stateless Slack slash-command handlers.**
   - Cannot persist approval queues, handoff traces, or per-agent spend tracking.

## 3. Core Architecture
- `POST /api/v1/team/message` (or `POST /slack/events` with HMAC verification) routes through `lead_router` -> specialist (`sales_followup`, `support_replies`, `weekly_reporting`).
- Read-only requests (`search_kb`) complete immediately (`status = completed`).
- Mutating/external-send proposals (`send_customer_email`, `issue_storeops_refund`, `post_weekly_digest`) are intercepted by the Python approval gate (`status = pending_approval`) and rendered as a Slack Block Kit approval card.
- `POST /api/v1/approvals/{id}/decide` (or `POST /slack/interactions`) approves (executes action + logs audit) or rejects (blocks execution permanently).
- Every agent turn records `agent_name`, `model`, `input_tokens`, `output_tokens`, `estimated_cost_usd`, and `latency_ms` in Postgres.
