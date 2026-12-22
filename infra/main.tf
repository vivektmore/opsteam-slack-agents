terraform {
  required_version = ">= 1.6"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.0"
    }
  }
}

provider "azurerm" {
  subscription_id = var.subscription_id
  features {}
}

provider "azuread" {}

data "azuread_client_config" "current" {}

locals {
  common_tags = {
    project = "opsteam-slack-agents"
    env     = "prod"
    owner   = "vivek"
  }
}

resource "azurerm_resource_group" "main" {
  name     = "rg-opsteam-slack-agents"
  location = var.location
  tags     = merge(local.common_tags, var.tags)
}

resource "azurerm_log_analytics_workspace" "main" {
  name                = "log-opsteam-slack-agents"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.5
  tags                = merge(local.common_tags, var.tags)
}

resource "azurerm_container_app_environment" "main" {
  name                       = "cae-opsteam-slack-agents"
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  logs_destination           = "log-analytics"
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  tags                       = merge(local.common_tags, var.tags)

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

resource "random_password" "db_admin" {
  length  = 32
  special = false
}

resource "random_password" "db_app" {
  length  = 32
  special = false
}

resource "random_password" "api_key" {
  length  = 32
  special = false
}

# Postgres runs as a sidecar on EmptyDir so idle cost stays near zero.
# On cold start the app container migrates and seeds the database before serving traffic.
resource "azurerm_container_app" "app" {
  name                         = "ca-opsteam-slack-agents"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = merge(local.common_tags, var.tags)

  secret {
    name  = "api-key"
    value = random_password.api_key.result
  }

  secret {
    name  = "pg-admin-pw"
    value = random_password.db_admin.result
  }

  secret {
    name  = "pg-app-pw"
    value = random_password.db_app.result
  }

  secret {
    name  = "database-url-admin"
    value = "postgresql+psycopg://opsteam:${random_password.db_admin.result}@127.0.0.1:5432/opsteam"
  }

  secret {
    name  = "database-url-app"
    value = "postgresql+psycopg://opsteam_app:${random_password.db_app.result}@127.0.0.1:5432/opsteam"
  }

  secret {
    name  = "anthropic-api-key"
    value = var.anthropic_api_key != "" ? var.anthropic_api_key : "unset"
  }

  secret {
    name  = "slack-bot-token"
    value = var.slack_bot_token != "" ? var.slack_bot_token : "unset"
  }

  secret {
    name  = "slack-signing-secret"
    value = var.slack_signing_secret != "" ? var.slack_signing_secret : "unset"
  }

  template {
    min_replicas = var.min_replicas
    max_replicas = 1

    volume {
      name         = "pgdata"
      storage_type = "EmptyDir"
    }

    container {
      name   = "postgres"
      image  = "postgres:16-alpine"
      cpu    = 0.25
      memory = "0.5Gi"

      env {
        name  = "POSTGRES_USER"
        value = "opsteam"
      }
      env {
        name        = "POSTGRES_PASSWORD"
        secret_name = "pg-admin-pw"
      }
      env {
        name  = "POSTGRES_DB"
        value = "opsteam"
      }
      env {
        name  = "PGDATA"
        value = "/var/lib/postgresql/data/pgdata"
      }

      volume_mounts {
        name = "pgdata"
        path = "/var/lib/postgresql/data"
      }
    }

    container {
      name   = "app"
      image  = var.image
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "APP_ENV"
        value = "production"
      }
      env {
        name  = "AUTOMATION_PAUSED"
        value = tostring(var.automation_paused)
      }
      env {
        name  = "PROVIDER"
        value = var.provider_mode
      }
      env {
        name        = "ANTHROPIC_API_KEY"
        secret_name = "anthropic-api-key"
      }
      env {
        name  = "ANTHROPIC_MODEL"
        value = var.anthropic_model
      }
      env {
        name  = "SLACK_TRANSPORT"
        value = var.slack_transport
      }
      env {
        name        = "SLACK_BOT_TOKEN"
        secret_name = "slack-bot-token"
      }
      env {
        name        = "SLACK_SIGNING_SECRET"
        secret_name = "slack-signing-secret"
      }
      env {
        name  = "SLACK_APPROVER_IDS"
        value = join(",", var.slack_approver_ids)
      }
      env {
        name        = "API_KEY"
        secret_name = "api-key"
      }
      env {
        name        = "POSTGRES_APP_PASSWORD"
        secret_name = "pg-app-pw"
      }
      env {
        name        = "DATABASE_URL_ADMIN"
        secret_name = "database-url-admin"
      }
      env {
        name        = "DATABASE_URL_APP"
        secret_name = "database-url-app"
      }

      startup_probe {
        transport               = "HTTP"
        port                    = 8000
        path                    = "/health"
        initial_delay           = 5
        interval_seconds        = 5
        failure_count_threshold = 24
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    traffic_weight {
      percentage      = 100
      latest_revision = true
    }
  }

  lifecycle {
    ignore_changes = [template[0].container[1].image]

    # "unset" would start the app and then fail on the first message.
    precondition {
      condition     = var.provider_mode != "anthropic" || var.anthropic_api_key != ""
      error_message = "provider_mode = anthropic needs anthropic_api_key."
    }
    precondition {
      condition     = var.slack_transport != "live" || (var.slack_bot_token != "" && var.slack_signing_secret != "" && length(var.slack_approver_ids) > 0)
      error_message = "slack_transport = live needs slack_bot_token, slack_signing_secret and slack_approver_ids."
    }
  }
}

resource "azuread_application" "deploy" {
  display_name = "sp-opsteam-slack-agents-deploy"
  owners       = [data.azuread_client_config.current.object_id]
}

resource "azuread_service_principal" "deploy" {
  client_id = azuread_application.deploy.client_id
  owners    = [data.azuread_client_config.current.object_id]
}

resource "azuread_application_federated_identity_credential" "github_production" {
  application_id = azuread_application.deploy.id
  display_name   = "github-production"
  audiences      = ["api://AzureADTokenExchange"]
  issuer         = "https://token.actions.githubusercontent.com"
  subject        = "repo:${var.github_repo}:environment:production"
}

resource "azurerm_role_assignment" "deploy_contributor" {
  scope                = azurerm_resource_group.main.id
  role_definition_name = "Contributor"
  principal_id         = azuread_service_principal.deploy.object_id
}

# Failure alert: an email when the app logs a failure.
resource "azurerm_monitor_action_group" "owner" {
  name                = "ag-opsteam-slack-agents"
  resource_group_name = azurerm_resource_group.main.name
  short_name          = "opsteam"
  tags                = var.tags

  dynamic "email_receiver" {
    for_each = var.budget_contact_emails
    content {
      name                    = "owner-${email_receiver.key}"
      email_address           = email_receiver.value
      use_common_alert_schema = true
    }
  }
}

resource "azurerm_monitor_scheduled_query_rules_alert_v2" "failures" {
  name                = "alert-opsteam-slack-agents-failures"
  display_name        = "opsteam-slack-agents: the app logged a failure"
  description         = "What to do: docs/operations.md, When something is wrong."
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  scopes              = [azurerm_log_analytics_workspace.main.id]
  severity            = 1
  tags                = var.tags

  # The window is longer than the interval, so a line that arrives late is still counted.
  evaluation_frequency = "PT15M"
  window_duration      = "PT30M"

  # One email when failures start and one when they stop, not one per check.
  auto_mitigation_enabled = true

  # The log table exists only once a container has written to it, so on the first apply Azure
  # would refuse the query.
  skip_query_validation = true

  criteria {
    # Claude and Slack failures are logged as warnings, so their messages count too.
    # Tests check these texts against the app's real log lines.
    query                   = <<-KQL
      ContainerAppConsoleLogs_CL
      | where ContainerAppName_s == "ca-opsteam-slack-agents"
      | where Log_s contains '"level": "ERROR"'
          or Log_s contains 'error=ProviderError'
          or Log_s contains 'slack_respond_failed'
    KQL
    time_aggregation_method = "Count"
    operator                = "GreaterThan"
    threshold               = 0
  }

  action {
    action_groups = [azurerm_monitor_action_group.owner.id]
  }
}

# Budget alerts on this project's resource group, set before the first deploy.
resource "azurerm_consumption_budget_resource_group" "monthly" {
  name              = "budget-${azurerm_resource_group.main.name}"
  resource_group_id = azurerm_resource_group.main.id
  amount            = var.monthly_budget_amount
  time_grain        = "Monthly"

  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", timestamp())
  }

  notification {
    enabled        = true
    operator       = "GreaterThanOrEqualTo"
    threshold      = 50
    threshold_type = "Actual"
    contact_emails = var.budget_contact_emails
  }

  notification {
    enabled        = true
    operator       = "GreaterThanOrEqualTo"
    threshold      = 100
    threshold_type = "Actual"
    contact_emails = var.budget_contact_emails
  }

  lifecycle {
    ignore_changes = [time_period]
  }
}
