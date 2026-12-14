# ADR 0005: The policy gate runs on every plan, and every rule is tested

Status: accepted (2024-08)

## Context

Reviewers kept catching the same mistakes in pull requests: a bucket without its public access
block, an unencrypted queue, a role with `s3:*` on `*`, a resource tagged for the wrong environment.
Review does not scale and is not consistent; plans are.

## Decision

- Policies are Rego (`policies/*.rego`, package `main`), evaluated by conftest on the JSON of every
  plan planectl makes, with three data documents: the service catalog, the environments, and the
  `env` and `service` of the stack being planned. No rule names an environment or a service: they are
  data.
- Every rule has an id (`TAG-001`, `S3-PAB-001`, ...) and reports the resource address it failed on.
- `policies/lib/plan.rego` holds the helpers. A new bucket's id is unknown at plan time, so a bucket's
  sub-resources (public access block, encryption, versioning) are related to it through the plan's
  configuration references within the same module.
- Every rule id that appears in `policies/*.rego` appears in a test under `policies/tests/`, and the
  tests pass (`conftest verify`).

## Consequences

`planectl apply` refuses a plan that fails a rule; `planectl verify` reports policy failures with
the rule id, the stack and the address, and fails (`H2-policy`) when a rule has no test or a test
fails.
