# ADR 0003: configuration is resolved at release time and travels with the version

Status: accepted

## Context

Services used to read their parameters from SSM whenever a container started. Two containers
of the same version could then run with different values, and nobody could say which values a
given release had been tested with.

## Decision

- Configuration values are SSM parameters, `/shipyard/<service>/<environment>/config/<key>`.
- The manifest lists the keys. Before a release publishes anything, the pipeline resolves every
  listed key for the target environment and stops if one has no value.
- The resolved values go into the function's environment as `SY_CONFIG` (a JSON object) with
  their hash as `SY_CONFIG_HASH`. A published version keeps the environment it was published
  with, so a version is its code *and* its configuration; the release record stores both hashes.
  Changing a value in SSM changes nothing that is running until the service is released again.
- A service reads its configuration once, at start-up, through `common/config.py`, never from
  SSM directly.
- Secrets do not go into the environment. A service fetches the current value of each declared
  secret from Secrets Manager (`shipyard/<service>/<name>`) when a container starts.
- `config/parameters.yaml` and `config/secrets.yaml` hold the values a new environment starts
  with. The `config` component creates what is missing and leaves existing values alone.

## Consequences

`shipctl verify` (rule `H3-config-contract`) fails when a manifest declares a key or a secret
without a starting value in `config/`, and when `config/parameters.yaml` carries a value no
manifest declares. Rule `H1-release-manifest` covers the other direction (code that reads an
undeclared key).
