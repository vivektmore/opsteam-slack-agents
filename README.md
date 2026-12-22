# Swanvik Ops Team (`opsteam-slack-agents`)

[![CI](https://github.com/vivektmore/opsteam-slack-agents/actions/workflows/ci.yml/badge.svg)](https://github.com/vivektmore/opsteam-slack-agents/actions/workflows/ci.yml) ![Python 3.12](https://img.shields.io/badge/python-3.12-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

Multi-agent Slack operations team for **Swanvik Group**: a lead router delegates Slack requests to three Claude specialist agents (`sales_followup`, `support_replies`, `weekly_reporting`) with versioned Markdown skills, deterministic Slack Block Kit human approvals for all external writes, a shared knowledge base, per-agent cost tracking, and eval traces.

[![A refund waits for approval and is approved, then an attempt to skip approval is rejected](docs/media/approve-or-reject.gif)](https://youtu.be/DcJ3QmoQhxc)

Recorded on a laptop with the built-in Slack simulator and the offline rules.

▶ **[Watch the 2-minute walkthrough](https://youtu.be/DcJ3QmoQhxc)**: a question, a refund that waits for approval and a sales email, then how it works, the test results and how to run it.

## What It Does
- **Lead Router + Specialist Skills:** Routes requests to `sales_followup`, `support_replies`, or `weekly_reporting`, each governed by a versioned skill file (`src/ops_team/skills/*.md`) and a strict Python tool allowlist.
- **Deterministic Human Approval Gate:** Any mutating or external-send tool (`send_customer_email`, `issue_storeops_refund`, `post_weekly_digest`) pauses in `pending_approval` with a Slack card that shows exactly what will run. Only people on the approver list can press **Approve** or **Reject**, and the card is replaced with who decided and what happened.
- **Cost Ledger, Traces & Workbench UI:** Tracks per-agent input/output tokens, estimated USD cost, and execution traces in Postgres, shown next to the conversation in a Slack-style workbench at `/`.

## Production Readiness

| Quality | What's in place | Where to look |
|---|---|---|
| **Security** | Each agent can use only its own tools; risky actions wait for a listed approver, enforced in code; Slack signatures are checked; CI scans for secrets, known vulnerabilities and code issues (CodeQL) and lists every dependency (SBOM); a [security policy](SECURITY.md) explains how to report a problem | [`orchestrator.py`](src/ops_team/orchestrator.py), [`slack_transport.py`](src/ops_team/slack_transport.py), [`ci.yml`](.github/workflows/ci.yml) |
| **Resilience** | Retries and a fallback model; repeated events and double clicks count once; a card from before a reset runs nothing | [Failure modes](#failure-modes), [`providers.py`](src/ops_team/providers.py) |
| **Observability** | Tokens, cost and latency of every agent step, shown in the workbench; JSON logs with secrets and personal data masked | [`models.py`](src/ops_team/models.py), [`log_setup.py`](src/ops_team/log_setup.py) |
| **Scalability** | Runs as **one replica**, by design: the database runs beside the app and is temporary. Growing past it needs a managed Postgres and shared tracking of events in progress | [ADR 0005](docs/adr/0005-azure-postgres-sidecar-and-least-privilege-roles.md) |
| **Maintainability** | Strict types, 89% branch coverage, 20 routing and approval scenarios on every pull request, and a record of each major decision | [Numbers](#numbers-measured-2026-12-20-offline-suite), [Decisions](#adrs--design-docs) |
| **Operational ownership** | A kill switch pauses the automation without a redeploy; a guide for health checks, logs, common faults, rollback and key changes; releases wait for CI; failure and budget alerts | [Operating the service](docs/operations.md), [`deploy.yml`](.github/workflows/deploy.yml) |

## Architecture
```mermaid
flowchart LR
  SLK[Slack Events / Workbench UI] --> API[FastAPI + Slack HMAC]
  API --> ROUTER[Lead Router Agent]
  ROUTER --> SPEC[Sales / Support / Reporting Specialist]
  SPEC --> KB[(Shared Postgres KB)]
  SPEC -->|Read-only| OUT[Direct Slack Reply]
  SPEC -->|Write Tool| GATE[Approval Gate + Block Kit]
  GATE -->|Human Approve| EXEC[Execute & Audit Trace]
```
Incoming Slack messages verify `X-Slack-Signature` (or workbench API key), route through `lead_router` to the matched specialist with shared KB context, and either reply directly (read-only) or pause for human approval while logging per-agent token costs and traces to Postgres 16.

## Quick Start
```bash
cp .env.example .env   # then update .env for your own configuration
docker compose up -d --build --wait app
uv run python scripts/smoke.py
```
Open <http://127.0.0.1:8000> for the workbench. It runs on offline rules, with no keys. To use Claude and a real Slack workspace, see [docs/deploying.md](docs/deploying.md).

The numbers below come from the offline rules. Claude and a real Slack workspace are covered by tests with stand-ins, not yet by a live run.

## Failure Modes
| Failure / Edge Case | Handling |
|---|---|
| Invalid or old `X-Slack-Signature` | Rejected with HTTP `401` before processing |
| Someone outside `SLACK_APPROVER_IDS` presses a button | Only they see a refusal; the request stays pending |
| Two people press, or one person presses twice | A row lock lets the first decision through; the second is told it's already decided |
| A card from before the database was reset | Says it has expired and runs nothing, because the button carries the request it was posted for |
| Slack's three-second limit | Events are acknowledged first and handled afterwards; repeats of the same event are ignored |
| Claude declines, times out or is down | Declined requests run again on a fallback model and other errors are retried; after that the person is asked to try again |
| Prompt injection asking to skip approval | Ignored; Python `APPROVAL_REQUIRED_TOOLS` gate still enforces `pending_approval` |
| Specialist attempts disallowed tool | Rejected by `AGENT_TOOL_ALLOWLIST` with `ValidationError` |
| Human rejects proposed action | Status marked `rejected`; external write is permanently blocked |
| Duplicate `request_id` | Returns existing pending approval record idempotently |

## Numbers (Measured 2026-12-20, Offline Suite)
| Metric | Result |
|---|---|
| Unit & integration tests | 43 passed, plus 1 on real PostgreSQL |
| Branch coverage | 89% (gate >= 80%) |
| Multi-agent routing & approval evals | 20 / 20 passed (100.0%) |
| Avg offline latency | 4.92 ms |
| Simulated 20-scenario token cost | $0.035720 |

## Tech Stack
Python 3.12, `uv`, FastAPI, SQLAlchemy 2.x, Alembic, PostgreSQL 16, Pydantic v2, Claude Messages API (official Python SDK, structured outputs), Slack Events & Block Kit, Docker, Terraform, GitHub Actions.

## Project Structure
- `src/ops_team/` — FastAPI API, orchestrator, versioned skills (`skills/*.md`), Claude providers, Slack transport, workbench UI
- `migrations/` — Alembic schema & least-privilege `opsteam_rw` role
- `evals/` — 20-scenario routing/approval benchmark (`scenarios.json`) and measured results (`latest_results.json`)
- `docs/specs/`, `docs/plans/`, `docs/adr/` — accepted design spec, implementation plan, and 6 ADRs
- `infra/` — Azure Container Apps Terraform with Postgres 16 sidecar

## ADRs & Design Docs
- Design Spec: `docs/specs/2026-12-18-opsteam-slack-agents-design.md`
- Implementation Plan: `docs/plans/2026-12-18-opsteam-slack-agents-plan.md`
- `docs/adr/0001-explicit-router-and-specialist-skills.md`
- `docs/adr/0002-deterministic-slack-approval-gate.md`
- `docs/adr/0003-simulator-and-live-slack-transport.md`
- `docs/adr/0004-per-agent-cost-and-trace-ledger.md`
- `docs/adr/0005-azure-postgres-sidecar-and-least-privilege-roles.md`
- `docs/adr/0006-slack-buttons-approver-list-and-request-binding.md`

## Deploy to Azure (Optional)
Terraform in `infra/` and the **Deploy** workflow (passwordless GitHub sign-in) put the app on Azure Container Apps. [docs/deploying.md](docs/deploying.md) has the steps, including the Slack app settings.

## Possible Next Steps
- Run approved actions against real systems; today an approval is only recorded, and no email or refund is sent.
- Connect live `storeops-mcp` HTTP tool calls for real-time order lookups inside `support_replies`.
- **Data retention:** Slack message text, agent traces and approver IDs stay in Postgres until deleted. Before real use, agree a retention period with the client (for example 90 days for traces, in line with GDPR or India's DPDP Act) and add a scheduled purge.

## Production & Engineering Standards
- **Privacy-Safe Structured Logging:** A shared redaction filter ([`log_setup.py`](src/ops_team/log_setup.py)) scrubs URL query strings, `Authorization` headers, API keys, emails, and phone numbers before log emission, verified by unit tests ([`test_logging.py`](tests/unit/test_logging.py)).
- **Code-Enforced Tool Allowlists & Human Approval Gates:** Per-agent `AGENT_TOOL_ALLOWLIST`, `APPROVAL_REQUIRED_TOOLS`, and `X-Slack-Signature` HMAC verification are enforced deterministically in Python ([`orchestrator.py`](src/ops_team/orchestrator.py), [`slack_transport.py`](src/ops_team/slack_transport.py)) so untrusted prompts cannot bypass Slack Block Kit sign-off.
- **Versioned Skills & Cost/Trace Ledger:** Specialist prompts live as versioned Markdown files ([`skills/`](src/ops_team/skills/)) and every run logs per-agent tokens, estimated USD cost, and execution traces to PostgreSQL.
- **Automated Quality Gates & Offline Evals:** Every pull request runs `ruff`, `mypy --strict`, `pytest` (`>= 80%` branch coverage gate), real PostgreSQL tests, 20 routing and prompt-injection approval scenarios ([`evals/scenarios.json`](evals/scenarios.json)), `gitleaks`, `pip-audit`, a banned-word check, Docker build + Trivy image scan, and Terraform validation ([`ci.yml`](.github/workflows/ci.yml)).
- **Least-Privilege Data & Zero-Secret Azure Delivery:** Database migrations ([`migrations/`](migrations/)) enforce a least-privilege application role, `compose.yaml` binds ports strictly to `127.0.0.1`, and [`deploy.yml`](.github/workflows/deploy.yml) gates releases on CI using passwordless Azure OIDC against [`infra/`](infra/) Terraform.
- **Kill Switch:** `AUTOMATION_PAUSED=true` stops the agents from taking new Slack or API requests within a minute, without a redeploy; approvals already waiting can still be decided ([operations guide](docs/operations.md#pause-automation-kill-switch)).

## Adapting This for Your Team
This codebase is structured for fast multi-agent customization: define your own specialist roles and Markdown skills under `src/ops_team/skills/`, plug in your CRM, helpdesk, or MCP tools behind each specialist's allowlist, configure which actions require Slack Block Kit approval and cost caps, and deploy directly into your Azure subscription via `infra/`.

---
*All company names, Slack channels, customers, orders, and contacts belong to fictional Swanvik Group and use synthetic data.*

**Hire me:** [Upwork](https://www.upwork.com/freelancers/~01415381fb8bfbf8bb) · [LinkedIn](https://www.linkedin.com/in/vivektmore/) · vivektmore@gmail.com
