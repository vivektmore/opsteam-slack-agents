# ADR 0003: Dual Simulator and Live Slack Transport with HMAC Verification

## Decision
Support both a browser-based Slack workbench (`SimulatorSlackTransport`) and live Slack Events/Interactions (`LiveSlackTransport`) with `X-Slack-Signature` v0 HMAC verification.
