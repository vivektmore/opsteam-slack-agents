# Deploying to Azure

Terraform in `infra/` creates the infrastructure; the **Deploy** workflow ships releases. Keep
real values in `infra/terraform.tfvars`, Terraform state and GitHub secrets. None is committed.

## What it creates

One resource group, `rg-opsteam-slack-agents`, with budget and failure alerts, a Log Analytics workspace, a
Container Apps environment and one container app (Postgres 16 alongside the app, at most one
replica), plus an Entra app registration that lets GitHub deploy without a stored password.
Terraform generates the database passwords and the API key. By default it runs the free offline
rules and the built-in workbench page; Claude and Slack are switched on in `terraform.tfvars`.

**The database resets when the app goes idle or is redeployed**, because Postgres stores its files
on the replica. Approval cards from before a reset say they have expired and run nothing. For data
that must survive, point the two database URLs in `infra/main.tf` at Azure Database for PostgreSQL.

## Steps

1. **Publish the first image.** Run the **Deploy** workflow by hand with **deploy** unticked, then
   set the package to public in its GitHub settings.
2. **Create the infrastructure.**
   ```sh
   cp infra/terraform.tfvars.example infra/terraform.tfvars   # then replace every value with your own
   terraform -chdir=infra init
   terraform -chdir=infra plan -out=main.tfplan
   terraform -chdir=infra apply main.tfplan
   ```
3. **Let GitHub deploy.** In **Settings > Environments > production**, add the secrets
   `AZURE_CLIENT_ID` (`terraform -chdir=infra output deploy_client_id`), `AZURE_TENANT_ID` and
   `AZURE_SUBSCRIPTION_ID`. Allow only `main` and `v*` tags, and add yourself as a reviewer if every
   release should wait for approval. Then set the repository variable `AZURE_DEPLOY` to `true`
   (**Settings > Secrets and variables > Actions > Variables**); without it, a tag publishes the
   image and leaves Azure alone. If the sign-in reports a subject mismatch, set `github_repo` to
   the form shown in the error and apply again.
4. **Release.** `git tag v1.0.0 && git push origin v1.0.0` runs CI, publishes the image, updates the
   app and checks `/health`.
5. **Open it.** `terraform -chdir=infra output app_url`, then paste the key from
   `terraform -chdir=infra output -raw api_key` into the page.

## Connecting Slack

1. Create an app at api.slack.com/apps. Under **OAuth & Permissions**, give the bot the scopes
   `app_mentions:read` and `chat:write`, and install it to your workspace.
2. In `terraform.tfvars`, set `slack_transport = "live"`, the bot token, the signing secret (**Basic
   Information**), `slack_approver_ids` (in a person's profile: **More > Copy member ID**) and
   `min_replicas = 1`. Then plan and apply. Slack waits only three seconds, less than a sleeping app
   needs to start, so one replica stays on and is billed.
3. **Event Subscriptions:** request URL `<app_url>/slack/events`, and subscribe to the bot event
   `app_mention` only; with `message.channels` as well, one mention would be answered twice.
4. **Interactivity & Shortcuts:** request URL `<app_url>/slack/interactions`.
5. Invite the app to a channel and mention it with a request. Actions come back as a card with
   **Approve** and **Reject**; only the people in `slack_approver_ids` can press them.

`terraform -chdir=infra destroy` removes everything. Delete the Slack app separately.
