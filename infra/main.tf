terraform {
  required_version = ">= 1.7.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
  }
}

provider "azurerm" {
  features {}
}

locals {
  common_tags = {
    project = "slack-agent-team"
    env     = "prod"
    owner   = "vivek"
  }
}

resource "azurerm_resource_group" "main" {
  name     = var.resource_group_name
  location = var.location
  tags     = local.common_tags
}

resource "azurerm_container_app_environment" "main" {
  name                = "cae-swanvik-ops-team"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.common_tags
}

resource "azurerm_container_app" "app" {
  name                         = "ca-swanvik-ops-team"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"
  tags                         = local.common_tags

  secret {
    name  = "api-key"
    value = var.api_key
  }

  secret {
    name  = "pg-admin-pw"
    value = var.postgres_admin_password
  }

  secret {
    name  = "pg-app-pw"
    value = var.postgres_app_password
  }

  template {
    min_replicas = 0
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
      volume_mounts {
        name = "pgdata"
        path = "/var/lib/postgresql/data"
      }
    }

    container {
      name   = "app"
      image  = var.container_image
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "PROVIDER"
        value = "fake"
      }
      env {
        name  = "SLACK_TRANSPORT"
        value = "simulator"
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
        name  = "DATABASE_URL_ADMIN"
        value = "postgresql+psycopg://opsteam:${var.postgres_admin_password}@127.0.0.1:5432/opsteam"
      }
      env {
        name  = "DATABASE_URL_APP"
        value = "postgresql+psycopg://opsteam_app:${var.postgres_app_password}@127.0.0.1:5432/opsteam"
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
}
