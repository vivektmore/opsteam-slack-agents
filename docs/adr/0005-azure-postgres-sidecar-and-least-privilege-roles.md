# ADR 0005: Azure Container Apps Postgres Sidecar and Least-Privilege Roles

## Decision
Deploy on Azure Container Apps (`min_replicas = 0`) with a Postgres 16 sidecar (`EmptyDir`), startup `ops-team bootstrap`, and least-privilege `opsteam_app` runtime role.
