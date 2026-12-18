"""Domain errors for Swanvik Ops Team."""

from __future__ import annotations


class OpsTeamError(Exception):
    """Base application error."""


class NotFoundError(OpsTeamError):
    """Requested resource does not exist."""


class ValidationError(OpsTeamError):
    """Invalid state transition or policy violation."""


class ProviderError(OpsTeamError):
    """External Claude or Slack API error."""
