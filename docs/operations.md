# Operating the service

What the owner of a running deployment checks and does. Setting it up is in
[deploying.md](deploying.md). Commands use the names fixed in
`infra/main.tf`.

## Who does what

The owner approves each release, holds `infra/terraform.tfvars` and the
Terraform state, and receives the budget emails. The people
in `slack_approver_ids` approve or reject what the agents propose.

## Health

`GET /health` answers 200 when the app is up and its database responds, and 503 when the database
doesn't. The startup probe, Docker and the deploy workflow use it.

## What to look at

- **The workbench:** pending approvals, each run's trace, and cost per agent.
- **Logs:** one JSON object per line: approvals requested, decided and refused, and failed events.
- **The `agent_traces` table:** tokens, estimated cost and latency of every agent step.

Follow the app's logs live:

```sh
az containerapp logs show --name ca-opsteam-slack-agents --resource-group rg-opsteam-slack-agents \
  --container app --follow
```

Or list the last day's warnings and errors, in the Log Analytics workspace `log-opsteam-slack-agents` (30 days are
kept):

```kusto
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(1d) and ContainerAppName_s == "ca-opsteam-slack-agents"
| extend entry = parse_json(Log_s)
| where tostring(entry.level) in ("WARNING", "ERROR")
| project TimeGenerated, level = tostring(entry.level), message = tostring(entry.message)
```

## Alerts

Both go to `budget_contact_emails`:

- **Failures:** every 15 minutes, Azure searches the last 30 minutes of logs for a Claude or Slack failure or an error.
  It sends one email when it finds any, then another when they stop. Failures in between send no
  further emails.
- **Budget:** at 50% and 100% of the monthly amount.

To see what set off the failure alert, run its search:

```kusto
ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(1d) and ContainerAppName_s == "ca-opsteam-slack-agents"
| where Log_s contains '"level": "ERROR"'
    or Log_s contains 'error=ProviderError'
    or Log_s contains 'slack_respond_failed'
| project TimeGenerated, Log_s
```

The alert reads the app's own log. It can't see an app that doesn't start, or requests that never
reach it.

## When something is wrong

| Sign | Likely cause | What to do |
|---|---|---|
| `/health` answers 503 | The database container is down or still starting | Read its log: the command above with `--container postgres` |
| The first request takes long | The app was asleep and is starting | Wait; it sleeps when idle to save cost |
| Data has disappeared | The app restarted or went to sleep | Expected, see "Limits to know" |
| Slack says the request URL fails, or 401 | The signing secret doesn't match the Slack app | Check it (below) |
| Mentions get no answer after a quiet spell | The app sleeps, and Slack waits only three seconds | Set `min_replicas = 1` ([deploying.md](deploying.md)) |
| `slack_event_failed` in the log | Claude is down, over its limit, or the key is wrong | The person was asked to try again; check the key (below) |
| `slack_approval_refused` in the log | Someone outside the approver list pressed a button | Nothing ran; add them to the list only if they should decide |

## Rolling back

Every release has an image tagged with its commit. Point the app at the last good one:

```sh
az containerapp update --name ca-opsteam-slack-agents --resource-group rg-opsteam-slack-agents \
  --container-name app --image ghcr.io/<github-owner>/opsteam-slack-agents:sha-<first 7 characters of the commit>
```

This starts a new replica with an empty database, which the older image sets up itself, so there
are no migrations to undo. Save any data you need first.

## Changing keys

A running app keeps its old secrets until it is restarted. After any change below:

```sh
az containerapp revision list --name ca-opsteam-slack-agents --resource-group rg-opsteam-slack-agents \
  --query "[].name" --output tsv
az containerapp revision restart --name ca-opsteam-slack-agents --resource-group rg-opsteam-slack-agents \
  --revision <name>
```

A restart also empties the database.

| Key | How |
|---|---|
| API key | Run `terraform -chdir=infra apply -replace=random_password.api_key`, then restart. Read the new key with `terraform -chdir=infra output -raw api_key`. |
| Anthropic | Make a new key, set `anthropic_api_key`, apply, restart, then delete the old one. |
| Slack bot token and signing secret | Renew them in the Slack app, set `slack_bot_token` and `slack_signing_secret`, apply, restart. |
| Database passwords | `terraform -chdir=infra apply -replace=random_password.db_admin` `-replace=random_password.db_app`, then restart: the new, empty database is created with the new password. |

GitHub signs in to Azure without a stored password, so there is no deployment key to change.

## Limits to know

- **The database is temporary.** Postgres runs beside the app, and its data is lost at every
  restart, release and idle spell. Move to Azure Database for PostgreSQL before keeping data that
  matters: it also brings automatic backups, which this setup doesn't have.
- **One replica.** A second one would have its own, separate database. How much load one replica
  takes has not been tested.
- **Pending approvals are lost at a restart.** Their old Slack cards say they have expired.
- **Approved actions are recorded, not carried out:** no email or refund is sent yet.
