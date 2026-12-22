# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Email the owner when the app fails (#25)
- Add kill switch, CodeQL, SBOM and security policy (#24)

### Documentation

- Add jump links under the README video
- Order README sections by build lifecycle (#28)
- Merge the two production sections into one (#27)
- Show code scanning, SBOM, security policy and kill switch in the readiness table (#26)
- Add production readiness table and operations guide (#22)
- Add Upwork link to the hire section (#23)
- Link the walkthrough video (#21)
- Compress the README GIF so the page loads faster (#20)

## [1.0.0] - 2026-12-20

### Added

- Chat-style workbench and release 1.0.0 (#19)
- Approve or reject from Slack, and an Azure setup that supports it (#18)
- Add PII/secret log redaction, sync uv 0.14.0, and prepare workflow hardening parity (#9)
- Initial implementation of slack-agent-team

### Changed

- Rename references to opsteam-slack-agents (#16)

### Fixed

- Find migrations in the container and run the quick start in CI (#15)
- Harden the Slack webhook and refuse default secrets (#11)
- Move DB URLs to secrets, add Consumption profile/PGDATA/probe, and upgrade azurerm to ~> 5.16 (#8)
- Use psycopg sql.Literal for role DDL and --no-cov on Postgres CI step

### Documentation

- Use the new repository name in the remaining places (#17)
- Add Production & Engineering Standards and team customization sections (#10)

### Build and CI

- Commit the Terraform provider lockfile and init with -lockfile=readonly (#13)
- Pin actions to SHAs and add pip-audit, Trivy and banned-word checks (#12)

### Maintenance

- Standardize copyright holder name to Vivek More (#14)
- Align dependabot, workflows, and pre-commit with reference repos

