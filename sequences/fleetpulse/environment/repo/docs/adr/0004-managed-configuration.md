# ADR 0004: Configuration that operations can change lives in SSM

Status: accepted

## Context

Per-model values and a handful of fleet-wide settings change more often than code, and the
people who change them do not deploy.

## Decision

- Fleet-wide settings are SSM parameters `/fleetpulse/settings/<name>`; per-model values are
  `/fleetpulse/models/<model>/<name>`. Their source is `config/settings.yaml` and
  `config/models.yaml`: `fleetctl deploy config` creates each parameter with the repository's
  value and never overwrites one that exists, so a published value survives a redeploy.
- Functions read configuration only through `common/config.py`. It caches a tree for
  `config_ttl_sec` seconds. When the cache is older than that it reads
  `/fleetpulse/config_version` and loads the tree again only if the version has changed.
- `fleetctl config publish NAME=VALUE ...` writes the values and then bumps
  `/fleetpulse/config_version`. A published value is therefore in effect everywhere within
  `config_ttl_sec` seconds, with no deploy.
- `fleetctl verify` (rule `H4-managed-config`) rejects function code that addresses the
  configuration tree itself, a setting that is asked for but not declared in
  `config/settings.yaml`, and a model that lacks a value other models have.

## Consequences

A value written to SSM without bumping the version is picked up only when a function's
container is replaced. Always publish through `fleetctl`.
