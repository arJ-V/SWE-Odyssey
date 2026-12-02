# ADR 0006: the `live` alias is the release

Status: accepted

## Context

Callers must not care which version of a service is current, and moving them from one version
to the next must be one small, reversible change.

## Decision

- Every pipeline-released service has an alias called `live`. Everything that calls the
  service calls `<service>:live`. Releasing is moving the alias; going back is moving it back.
- `$LATEST` is the pipeline's workbench. Nothing calls it and nothing may depend on what it
  currently holds.
- An alias can split traffic: besides its main version it may carry weights that send a share
  of calls to other versions. `lambda_ops.alias()` returns both
  (`{"version": "7", "weights": {"8": 0.1}}`); an alias in its normal state has no weights.
- The control plane we run on refuses to *add* weights to an existing alias (clearing them, or
  moving the main version, is fine). `lambda_ops.set_alias_weights()` therefore replaces the
  alias: it deletes it and creates it again with the weights. For a few milliseconds the alias
  does not resolve and a call through it fails. Clients of the edge make a second attempt on a
  5xx for this reason (`tools/call_service.py` does the same).
- Permissions granted on the alias survive the replacement.

## Consequences

Alias changes go through `common/lambda_ops.py` and happen only inside the pipeline (rule
`H4-lock-discipline`).
