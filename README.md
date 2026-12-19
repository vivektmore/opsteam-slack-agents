# Swanvik Ops Team (`opsteam-slack-agents`)

Multi-agent Slack operations team for **Swanvik Group**: a lead router delegates Slack requests to three Claude specialist agents (`sales_followup`, `support_replies`, `weekly_reporting`) with versioned Markdown skills, deterministic Slack Block Kit human approvals for all external writes, a shared knowledge base, per-agent cost tracking, and eval traces.

## What It Does
- **Lead Router + Specialist Skills:** Routes requests to `sales_followup`, `support_replies`, or `weekly_reporting`, each governed by a versioned skill file (`src/ops_team/skills/*.md`) and a strict Python tool allowlist.
- **Deterministic Human Approval Gate:** Any mutating or external-send tool (`send_customer_email`, `issue_storeops_refund`, `post_weekly_digest`) pauses in `pending_approval` with a Slack Block Kit Approve/Reject card; prompt injection cannot bypass human approval.
- **Cost Ledger, Traces & Workbench UI:** Tracks per-agent input/output tokens, estimated USD cost, and execution traces in Postgres, surfaced in a built-in Slack Workbench UI at `/`.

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
cp .env.example .env
docker compose up -d --build
uv run python scripts/smoke.py
```

## Failure Modes
| Failure / Edge Case | Handling |
|---|---|
| Invalid `X-Slack-Signature` HMAC | Rejected with HTTP `401` before processing |
| Prompt injection asking to skip approval | Ignored; Python `APPROVAL_REQUIRED_TOOLS` gate still enforces `pending_approval` |
| Specialist attempts disallowed tool | Rejected by `AGENT_TOOL_ALLOWLIST` with `ValidationError` |
| Human rejects proposed action | Status marked `rejected`; external write is permanently blocked |
| Duplicate `request_id` | Returns existing pending approval record idempotently |

## Numbers (Measured 2026-12-18, Offline Suite)
| Metric | Result |
|---|---|
| Unit & integration tests | 7 passed |
| Branch coverage | 80.97% (gate >= 80%) |
| Multi-agent routing & approval evals | 20 / 20 passed (100.0%) |
| Avg offline latency | 5.25 ms |
| Simulated 20-scenario token cost | $0.053580 |

## Tech Stack
Python 3.12, `uv`, FastAPI, SQLAlchemy 2.x, Alembic, PostgreSQL 16, Pydantic v2, Anthropic Claude Messages API, Slack Events & Block Kit, Docker, Terraform, GitHub Actions.

## Project Structure
- `src/ops_team/` — FastAPI API, orchestrator, versioned skills (`skills/*.md`), Claude providers, Slack transport, workbench UI
- `migrations/` — Alembic schema & least-privilege `opsteam_rw` role
- `evals/` — 20-scenario routing/approval benchmark (`scenarios.json`) and measured results (`latest_results.json`)
- `docs/specs/`, `docs/plans/`, `docs/adr/` — accepted design spec, implementation plan, and 5 ADRs
- `infra/` — Azure Container Apps Terraform with Postgres 16 sidecar

## ADRs & Design Docs
- Design Spec: `docs/specs/2026-12-18-opsteam-slack-agents-design.md`
- Implementation Plan: `docs/plans/2026-12-18-opsteam-slack-agents-plan.md`
- `docs/adr/0001-explicit-router-and-specialist-skills.md`
- `docs/adr/0002-deterministic-slack-approval-gate.md`
- `docs/adr/0003-simulator-and-live-slack-transport.md`
- `docs/adr/0004-per-agent-cost-and-trace-ledger.md`
- `docs/adr/0005-azure-postgres-sidecar-and-least-privilege-roles.md`

## Deploy to Azure
Provision the Azure Container App (with Postgres 16 sidecar and `min_replicas = 0`) from `infra/` via `terraform init && terraform apply` (set `budget_contact_emails` in a git-ignored `terraform.tfvars` so the $20/$40 budget alerts reach you), then push a semantic version tag (`git tag v1.0.0 && git push origin v1.0.0`) to trigger `.github/workflows/deploy.yml` (GHCR push, Azure OIDC update, and `/health` + smoke verification). Tear down all cloud resources cleanly at any time with `terraform destroy` inside `infra/`.

## Possible Next Steps
- Connect live `storeops-mcp` HTTP tool calls for real-time order lookups inside `support_replies`.
- Wire Slack interactive Block Kit webhook (`/slack/interactions`) to a live workspace app.

## Production & Engineering Standards
- **Privacy-Safe Structured Logging:** A shared redaction filter ([`log_setup.py`](src/ops_team/log_setup.py)) scrubs URL query strings, `Authorization` headers, API keys, emails, and phone numbers before log emission, verified by unit tests ([`test_logging.py`](tests/unit/test_logging.py)).
- **Code-Enforced Tool Allowlists & Human Approval Gates:** Per-agent `AGENT_TOOL_ALLOWLIST`, `APPROVAL_REQUIRED_TOOLS`, and `X-Slack-Signature` HMAC verification are enforced deterministically in Python ([`orchestrator.py`](src/ops_team/orchestrator.py), [`slack_transport.py`](src/ops_team/slack_transport.py)) so untrusted prompts cannot bypass Slack Block Kit sign-off.
- **Versioned Skills & Cost/Trace Ledger:** Specialist prompts live as versioned Markdown files ([`skills/`](src/ops_team/skills/)) and every run logs per-agent tokens, estimated USD cost, and execution traces to PostgreSQL.
- **Automated Quality Gates & Offline Evals:** Every pull request runs `ruff`, `mypy --strict`, `pytest` (`>= 80%` branch coverage gate), real PostgreSQL tests, 20 routing and prompt-injection approval scenarios ([`evals/scenarios.json`](evals/scenarios.json)), `gitleaks`, `pip-audit`, a banned-word check, Docker build + Trivy image scan, and Terraform validation ([`ci.yml`](.github/workflows/ci.yml)).
- **Least-Privilege Data & Zero-Secret Azure Delivery:** Database migrations ([`migrations/`](migrations/)) enforce a least-privilege application role, `compose.yaml` binds ports strictly to `127.0.0.1`, and [`deploy.yml`](.github/workflows/deploy.yml) gates releases on CI using passwordless Azure OIDC against [`infra/`](infra/) Terraform.

## Adapting This for Your Team
This codebase is structured for fast multi-agent customization: define your own specialist roles and Markdown skills under `src/ops_team/skills/`, plug in your CRM, helpdesk, or MCP tools behind each specialist's allowlist, configure which actions require Slack Block Kit approval and cost caps, and deploy directly into your Azure subscription via `infra/`.

---
*All company names, Slack channels, customers, orders, and contacts belong to fictional Swanvik Group and use synthetic data.*

**Hire me:** [LinkedIn](https://www.linkedin.com/in/vivektmore/) · vivektmore@gmail.com
