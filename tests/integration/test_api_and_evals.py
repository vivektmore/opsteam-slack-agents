from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from ops_team.api import create_app
from ops_team.bootstrap import bootstrap
from ops_team.config import Settings
from ops_team.eval_runner import run_eval_suite, save_eval_results


def _sign(secret: str, ts: str, body: bytes) -> str:
    return (
        "v0="
        + hmac.new(secret.encode(), f"v0:{ts}:{body.decode()}".encode(), hashlib.sha256).hexdigest()
    )


def test_api_slack_events_and_approvals(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    app = create_app(settings=settings, session_factory=session_factory)
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/api/v1/approvals").status_code == 401

    # Slack URL verification challenge with valid HMAC
    ts = "1766000000"
    payload = json.dumps({"type": "url_verification", "challenge": "xyz123"}).encode()
    resp = client.post(
        "/slack/events",
        content=payload,
        headers={
            "X-Slack-Request-Timestamp": ts,
            "X-Slack-Signature": _sign(settings.slack_signing_secret, ts, payload),
        },
    )
    assert resp.status_code == 200
    assert resp.json()["challenge"] == "xyz123"

    # Slack event callback
    evt_payload = json.dumps(
        {"event_id": "Ev123", "event": {"channel": "#ops", "text": "Post weekly digest"}}
    ).encode()
    evt_resp = client.post(
        "/slack/events",
        content=evt_payload,
        headers={
            "X-Slack-Request-Timestamp": ts,
            "X-Slack-Signature": _sign(settings.slack_signing_secret, ts, evt_payload),
        },
    )
    assert evt_resp.status_code == 200
    assert evt_resp.json()["status"] == "pending_approval"

    headers = {"X-API-Key": settings.api_key}
    approvals = client.get("/api/v1/approvals", headers=headers).json()["approvals"]
    assert len(approvals) == 1
    aid = approvals[0]["approval_id"]

    dec = client.post(
        f"/api/v1/approvals/{aid}/decide",
        headers=headers,
        json={"decision": "reject", "decided_by": "ops@swanvik.example.com"},
    )
    assert dec.status_code == 200
    assert dec.json()["status"] == "rejected"

    assert len(client.get("/api/v1/traces", headers=headers).json()["traces"]) == 2
    assert "total_cost_usd" in client.get("/api/v1/costs", headers=headers).json()
    assert len(client.get("/api/v1/kb", headers=headers).json()["articles"]) == 3


def test_sqlite_bootstrap_idempotent(tmp_path: Path) -> None:
    db_file = tmp_path / "ops.db"
    cfg = Settings(
        database_url_admin=f"sqlite:///{db_file}",
        database_url_app=f"sqlite:///{db_file}",
    )
    bootstrap(cfg)
    bootstrap(cfg)
    assert db_file.exists()


def test_offline_evals_pass_20_scenarios(tmp_path: Path) -> None:
    report = run_eval_suite(offline=True)
    assert report["total"] == 20
    assert report["passed"] == 20
    out = tmp_path / "results.json"
    save_eval_results(report, out)
    assert out.exists()
