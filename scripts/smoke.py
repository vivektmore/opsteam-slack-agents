"""Smoke test against a running Swanvik Ops Team instance."""

from __future__ import annotations

import os
import sys

import httpx

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
API_KEY = os.environ.get("API_KEY", "sat_local_development_key_not_secret")


def main() -> int:
    headers = {"X-API-Key": API_KEY}
    with httpx.Client(base_url=BASE_URL, timeout=15.0) as client:
        client.get("/health").raise_for_status()

        # 1. Read-only KB query completes immediately
        ro = client.post(
            "/api/v1/team/message",
            headers=headers,
            json={
                "request_id": "smoke-ro-1",
                "channel_id": "#ops-desk",
                "text": "What are our weekly KPI targets?",
            },
        )
        ro.raise_for_status()
        assert ro.json()["status"] == "completed"

        # 2. Mutating refund request pauses for human approval
        mut = client.post(
            "/api/v1/team/message",
            headers=headers,
            json={
                "request_id": "smoke-mut-1",
                "channel_id": "#support",
                "text": "Issue a refund for order ORD-1042.",
            },
        )
        mut.raise_for_status()
        body = mut.json()
        assert body["status"] == "pending_approval"
        approval_id = body["approval_id"]

        # 3. Human approves execution
        dec = client.post(
            f"/api/v1/approvals/{approval_id}/decide",
            headers=headers,
            json={"decision": "approve", "decided_by": "ops-lead@swanvik.example.com"},
        )
        dec.raise_for_status()
        assert dec.json()["status"] == "approved"

    sys.stdout.write("Smoke test passed.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
