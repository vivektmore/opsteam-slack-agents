# ADR 0002: Deterministic Approval Gate for All Mutating Tools

## Decision
Classify tools into `READ_ONLY_TOOLS` and `APPROVAL_REQUIRED_TOOLS` in Python. No prompt text or model output can execute an approval-required tool without a persisted human approval decision.
