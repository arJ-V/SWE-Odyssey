# ADR 0002: One catalog for services and environments; tags and names come from it

Status: accepted (2024-03)

## Context

Cost reports and incident routing read three tags on every resource: `env`, `service` and `owner`.
When stacks wrote their tags by hand, a copied stack kept its source's tags, owners went stale
after reorganisations, and new services were created in environments nobody had agreed to run.

## Decision

- `catalog/services.yaml` lists every service: owning team (`team-<name>`), tier and the environments
  it runs in. `catalog/environments.yaml` lists the environments, in rollout order, and whether each
  is protected (ADR 0003).
- A stack is `stacks/<env>/<service>/`; its `stack.yaml` repeats env and service, and planectl passes
  them to OpenTofu as `var.env` and `var.service`.
- Every stack calls `modules/context/v1.0` as `module "ctx"` with those two variables. The context
  reads the catalog and returns `tags` (`env`, `service`, `owner`) and `name_prefix`
  (`tp-<env>-<service>`). v2 modules take the whole context as their `context` input; v1 modules
  take `module.ctx.tags`. A service or environment the catalog does not list, or an environment the
  service does not run in, fails the plan in the context module.
- No stack writes its tags by hand.

## Consequences

The static rule `H2-catalog` checks stacks against the catalog; the policy gate (ADR 0005) checks
every planned resource's tags against the stack's environment and service and the catalog's owner.
A new service starts with its catalog entry (`docs/runbooks/new-service.md`).
