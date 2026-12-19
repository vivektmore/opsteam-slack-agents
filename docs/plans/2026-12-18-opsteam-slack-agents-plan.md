# Implementation Plan — Swanvik Ops Team (`opsteam-slack-agents`)

> Companion to `docs/specs/2026-12-18-opsteam-slack-agents-design.md`.

## Phase 1: Schema, Skills & Configuration
- Initialize `pyproject.toml` (Python 3.12, `uv`, `ruff`, `mypy --strict`, `pytest-cov >= 80%`).
- Author versioned Markdown skills (`src/ops_team/skills/{lead_router,sales_followup,support_replies,weekly_reporting}.md`) and `skills.py` tool allowlists.
- Implement `models.py`, `db.py`, Alembic migration `0001_initial.py` (`opsteam_rw` role), and `bootstrap.py` (seeded shared KB).
- Verify: `uv sync --python 3.12 && uv run mypy`.

## Phase 2: Claude Providers & Slack Transport
- Implement `providers.py` (`FakeClaudeProvider`, `AnthropicClaudeProvider`, token-to-USD cost estimator).
- Implement `slack_transport.py` (`X-Slack-Signature` v0 HMAC verification, Block Kit approval card builder, `SimulatorSlackTransport`, `LiveSlackTransport`).
- Verify: `uv run pytest tests/unit/test_skills_and_slack.py`.

## Phase 3: Multi-Agent Orchestrator, Approval Gate & UI
- Implement `orchestrator.py` (lead router -> specialist -> KB lookup -> deterministic approval gate for mutating tools -> per-agent trace & cost persistence).
- Implement `api.py` (`/slack/events`, `/api/v1/team/message`, `/api/v1/approvals/*`, `/api/v1/traces`, `/api/v1/costs`, `/api/v1/kb`) and Slack Workbench UI (`static/index.html`).
- Verify: `uv run pytest tests/integration/test_api_and_evals.py`.

## Phase 4: 20-Scenario Eval Suite, Containerization & Cloud Infra
- Build 20-scenario routing, approval-gate, and prompt-injection eval suite (`evals/scenarios.json`, `eval_runner.py`).
- Add `Dockerfile` (uid 10001), `compose.yaml`, `scripts/smoke.py`, Terraform (`infra/`), and GitHub Actions (`ci.yml`, `deploy.yml`).
- Verify: `uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest && uv run ops-team eval --offline`.
