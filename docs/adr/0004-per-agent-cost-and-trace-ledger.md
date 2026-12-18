# ADR 0004: Per-Agent Token Cost and Eval Trace Ledger

## Decision
Persist every router and specialist step in Postgres (`agent_traces`) with token counts, estimated USD cost, latency, and tool decisions for transparent operations monitoring.
