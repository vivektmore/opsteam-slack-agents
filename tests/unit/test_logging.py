"""Unit tests for PII and secret log redaction."""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest

from ops_team.log_setup import (
    JsonStderrFormatter,
    RedactingFilter,
    configure_logging,
    redact_fields,
    redact_text,
)


def _sample_prefixed(prefix: str, sep: str, tag: str) -> str:
    return sep.join((prefix, "unit", tag))


def _sample_value(tag: str) -> str:
    return "-".join(("unit", "sample", tag))


@pytest.fixture
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    root_handlers = list(root.handlers)
    root_level = root.level
    uv_loggers = [logging.getLogger(name) for name in ("uvicorn.access", "uvicorn.error")]
    uv_filters = {logger.name: list(logger.filters) for logger in uv_loggers}
    yield
    root.handlers[:] = root_handlers
    root.setLevel(root_level)
    for logger in uv_loggers:
        logger.filters[:] = uv_filters[logger.name]


def test_redact_text_strips_query_strings_secrets_and_pii() -> None:
    query_val = _sample_value("query")
    bearer_val = _sample_value("bearer")
    header_val = _sample_value("apikey")
    sat_cred = _sample_prefixed("sat", "_", "one")
    slack_cred = _sample_prefixed("xoxb", "-", "one")
    anthropic_cred = _sample_prefixed("sk-ant", "-", "one")
    header_pair = ": ".join(("X-Api-Key", header_val))
    raw = (
        f'127.0.0.1:8000 - "POST /slack/events?token={query_val}&email=ops@example.com '
        f'HTTP/1.1" 200 Authorization: Bearer {bearer_val} {header_pair} '
        f"{sat_cred} {slack_cred} {anthropic_cred} "
        "alex@swanvik.example.com +12125550142 555-0199 #ops-desk 2026-12-19"
    )
    scrubbed = redact_text(raw)
    assert query_val not in scrubbed
    assert bearer_val not in scrubbed
    assert header_val not in scrubbed
    assert sat_cred not in scrubbed
    assert slack_cred not in scrubbed
    assert anthropic_cred not in scrubbed
    assert "ops@example.com" not in scrubbed
    assert "alex@swanvik.example.com" not in scrubbed
    assert "+12125550142" not in scrubbed
    assert "555-0199" not in scrubbed
    assert "POST /slack/events HTTP/1.1" in scrubbed
    assert "127.0.0.1:8000" in scrubbed
    assert "#ops-desk" in scrubbed
    assert "2026-12-19" in scrubbed


def test_redact_fields_masks_sensitive_keys_and_nested_values() -> None:
    bearer_val = _sample_value("alpha")
    scrubbed = redact_fields(
        {
            "user_email": "priya@swanvik.example.com",
            "decided_by": "ops.lead@swanvik.example.com",
            "text": "Send follow-up quote to client",
            "reply_text": "Draft reply with private notes",
            "authorization": f"Bearer {bearer_val}",
            "approval_id": 7,
            "latency_ms": 22,
            "nested": {"note": "Ping bob@example.com or 555-0142", "items": ("+15550100", 3)},
        }
    )
    assert scrubbed == {
        "user_email": "[REDACTED]",
        "decided_by": "[REDACTED]",
        "text": "[REDACTED]",
        "reply_text": "[REDACTED]",
        "authorization": "[REDACTED]",
        "approval_id": 7,
        "latency_ms": 22,
        "nested": {
            "note": "Ping [REDACTED_EMAIL] or [REDACTED_PHONE]",
            "items": ["[REDACTED_PHONE]", 3],
        },
    }


@pytest.mark.usefixtures("restore_logging")
def test_configure_logging_redacts_json_output_uvicorn_and_exceptions() -> None:
    configure_logging("INFO")
    configure_logging("INFO")

    root_handler = logging.getLogger().handlers[0]
    assert isinstance(root_handler, logging.StreamHandler)
    assert isinstance(root_handler.formatter, JsonStderrFormatter)
    stream = io.StringIO()
    root_handler.setStream(stream)

    query_val = _sample_value("gamma")
    err_cred = _sample_prefixed("sat", "_", "two")
    field_cred = _sample_prefixed("xoxb", "-", "two")

    uv_access = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, RedactingFilter) for f in uv_access.filters) == 1
    uv_access.info(
        '%s - "%s %s HTTP/%s" %d',
        "127.0.0.1:8000",
        "POST",
        f"/slack/events?challenge={query_val}",
        "1.1",
        200,
    )

    app_logger = logging.getLogger("ops_team")
    try:
        raise RuntimeError(f"Slack dispatch failed for ops@example.com using {err_cred}")
    except RuntimeError:
        app_logger.exception(
            "dispatch failed",
            extra={
                "fields": {
                    "request_id": "req-1",
                    "slack_bot_token": field_cred,
                    "user_email": "ops@example.com",
                }
            },
        )

    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert len(lines) == 2

    access_line = lines[0]
    assert access_line["message"] == '127.0.0.1:8000 - "POST /slack/events HTTP/1.1" 200'
    assert query_val not in access_line["message"]

    error_line = lines[1]
    assert error_line["request_id"] == "req-1"
    assert error_line["slack_bot_token"] == "[REDACTED]"
    assert error_line["user_email"] == "[REDACTED]"
    assert "ops@example.com" not in str(error_line["exception"])
    assert err_cred not in str(error_line["exception"])
    assert field_cred not in json.dumps(error_line)


def test_an_error_line_matches_the_failure_alert() -> None:
    record = logging.LogRecord("app", logging.ERROR, __file__, 1, "broken", None, None)
    text = '"level": "ERROR"'
    assert text in JsonStderrFormatter().format(record)
    assert text in Path("infra/main.tf").read_text(encoding="utf-8")
