variable "subscription_id" {
  type        = string
  description = "Azure subscription ID"
}

variable "location" {
  type        = string
  default     = "eastus2"
  description = "Azure region"
}

variable "image" {
  type        = string
  description = "Image for the first apply, e.g. ghcr.io/<owner>/opsteam-slack-agents:sha-<commit>; later releases come from the Deploy workflow"
}

variable "github_repo" {
  type        = string
  default     = "vivektmore/opsteam-slack-agents"
  description = "Repository part of GitHub's OIDC subject: owner/name, or owner@<owner-id>/name@<repo-id> when the repository uses immutable IDs"
}

variable "provider_mode" {
  type        = string
  default     = "fake"
  description = "Who answers: fake (offline rules, no cost) or anthropic (Claude)"

  validation {
    condition     = contains(["fake", "anthropic"], var.provider_mode)
    error_message = "provider_mode is fake or anthropic."
  }
}

variable "anthropic_api_key" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Claude API key, needed when provider_mode is anthropic"
}

variable "anthropic_model" {
  type        = string
  default     = "claude-sonnet-5-5"
  description = "Claude model for the router and the specialists"
}

variable "slack_transport" {
  type        = string
  default     = "simulator"
  description = "simulator (the built-in workbench page) or live (a Slack app)"

  validation {
    condition     = contains(["simulator", "live"], var.slack_transport)
    error_message = "slack_transport is simulator or live."
  }
}

variable "slack_bot_token" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Bot token (xoxb-...) of the Slack app"
}

variable "slack_signing_secret" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Signing secret of the Slack app"
}

variable "slack_approver_ids" {
  type        = list(string)
  default     = []
  description = "Slack member IDs (U...) allowed to press Approve or Reject"
}

variable "min_replicas" {
  type        = number
  default     = 0
  description = "0 scales to zero when idle; use 1 with live Slack, which waits only three seconds and needs pending approvals kept"
}

variable "tags" {
  type = map(string)
  default = {
    project = "opsteam-slack-agents"
    managed = "terraform"
  }
}

variable "monthly_budget_amount" {
  description = "Monthly budget for this resource group, in the subscription's billing currency (USD, EUR, INR, ...); alerts fire at 50% and 100%. No default, because the same number means a different amount in each currency."
  type        = number
}

variable "budget_contact_emails" {
  description = "Email addresses that receive budget and failure alerts (set in terraform.tfvars, not committed)."
  type        = list(string)

  validation {
    condition     = length(var.budget_contact_emails) > 0
    error_message = "Provide at least one budget alert email."
  }
}

variable "automation_paused" {
  description = "Kill switch: true pauses automated actions (see docs/operations.md)."
  type        = bool
  default     = false
}
