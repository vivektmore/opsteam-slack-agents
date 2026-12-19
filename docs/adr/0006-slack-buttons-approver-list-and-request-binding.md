# 0006. Slack buttons: approver list and request binding
- Status: Accepted
- Date: 2026-12-20

## Context
Anyone in a channel can press a button on a card. Slack's signature proves that a press came from
Slack, not that the person may approve. Approval numbers start again when the database is
recreated (ADR 0005), while old cards stay in the channel. Slack also waits only three seconds.

## Decision
`POST /slack/interactions` accepts a press only from the member IDs in `SLACK_APPROVER_IDS`, which
live Slack requires at startup. Each button carries its request ID, and the decision is refused when
that doesn't match the stored request. Events are acknowledged first and handled in a background
task. In production without live Slack, both Slack routes answer 404.

## Alternatives considered
- Anyone in the channel may approve: simple, but one wrong invite gives away the approval.
- Look up a Slack user group on each press: no list to maintain, but needs another scope and a call
  inside the three seconds.
- A job queue for events: survives a restart, but adds a service; Slack's own retries cover a cold
  start.

## Consequences
Changing approvers means changing a setting and restarting. A restart while a message is being
handled loses that message, and the person has to ask again.
