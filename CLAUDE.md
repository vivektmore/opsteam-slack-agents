# CLAUDE.md — Swanvik Ops Team (`slack-agent-team`)

## Purpose
Multi-agent Slack operations team powered by Claude skills, specialist handoffs, Slack Block Kit human approvals, shared KB, per-agent cost tracking, and eval traces for **Swanvik Group**.

## Conventions
- Fictional-client policy: all data belongs to fictional Swanvik Group. Never use banned words ("demo", "demos", "portfolio", "sample project", "freelance", "freelancing") in committed files outside this rule. Use `example.com` emails and `555-0100`..`555-0199` phone numbers only.
- Quality gates: `uv run ruff format --check .`, `uv run ruff check .`, `uv run mypy`, `uv run pytest` (>=80% branch coverage), `uv run ops-team eval --offline`.
- Logging: structured JSON on `stderr`; pass `log_config=None` to `uvicorn.run`.
- Safety: every mutating or external-send tool (`send_customer_email`, `post_weekly_digest`, `issue_storeops_refund`) is gated in Python and requires explicit human approval before execution.
