# CLAUDE.md — Swanvik Ops Team (`opsteam-slack-agents`)

Multi-agent Slack operations team: a lead router hands requests to three Claude specialists, with human approval for every external write.
Swanvik Group is a fictional company; all Slack channels, customers and orders are synthetic.

## Commands
- Setup: `uv sync` then `cp .env.example .env`
- Run the stack: `docker compose up -d --build` (app on `127.0.0.1:8000`)
- Run locally without Docker: `uv run ops-team serve`
- Migrate + seed (Alembic, least-privilege role, KB articles): `uv run ops-team bootstrap`
- Tests: `uv run pytest` (unit + API, >=80% branch coverage) and `uv run pytest -m postgres --no-cov` (needs Docker)
- Lint / format / types: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`
- Evals: `uv run ops-team eval --offline`
- Smoke test a running stack: `uv run python scripts/smoke.py`

## Layout
- `src/ops_team/` — API and Slack webhook (`api.py`), router and approval gate (`orchestrator.py`), allowlists (`skills.py`), Slack transport, providers, settings
- `src/ops_team/skills/` — versioned Markdown skill per agent; changes are prompt changes and re-run evals
- `migrations/` — Alembic migrations (never edit existing versions; add a new one)
- `tests/` — `unit/`, `integration/` (Postgres via Testcontainers), `e2e/` (compose stack)
- `evals/` — routing and prompt-injection scenarios and latest results
- `infra/` — Terraform for Azure Container Apps (`docs/deploying.md`); `docs/adr/` — decisions; `docs/specs/`, `docs/plans/` — design and plan

## Conventions
- Tool allowlists and `APPROVAL_REQUIRED_TOOLS` live in `skills.py` and are enforced in Python; never rely on prompt text for them.
- Slack requests are HMAC-verified and rejected when older than five minutes; the bot ignores its own messages and Slack retries of a handled event.
- Buttons: only `SLACK_APPROVER_IDS` may decide, and a press must carry the request ID of the stored approval. Never decide from the number alone.
- Text from people or the model goes through `escape_mrkdwn()` before Slack and `esc()` before the page.
- Secrets are `SecretStr`; `APP_ENV=production` and `SLACK_TRANSPORT=live` refuse the public local defaults in `.env.example`.
- Tests and evals use the fake provider and the simulator transport; never call Anthropic or Slack in CI.
- Logging is JSON on stderr through `log_setup.py` redaction; pass `log_config=None` to `uvicorn.run`.

## Don'ts
- No secrets, real company names, real people or real emails; use `example.com` and `555-01xx` numbers.
- Don't use the words "demo", "demos", "portfolio", "sample project", "freelance" or "freelancing" in committed files (CI checks this, except in this file).
- No new dependencies without a reason in the PR description.

## Definition of Done
- `ruff`, `mypy`, `pytest` and the offline evals pass.
- README, ADRs or specs updated when behaviour or a decision changes.
