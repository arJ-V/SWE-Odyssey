# ADR 0001: Every event type is declared in the taxonomy

Status: accepted

## Context

Audit events are read years after they were written, by people who did not write the code that
emitted them. A field that appears in some events and not in others, or a personal value that
slipped into a free-text field, cannot be repaired afterwards.

## Decision

An event type exists when `taxonomy/<type>.yaml` exists. The file says which fields an event of
the type carries (`required`, `optional`), which of them hold personal data (`personal`) or single
out a person without being personal data in themselves (`linkable`, optional), how long
events of the type are kept (`retention`, a class from `policy/retention.yaml`) and whether the
type belongs to a tenant (`tenant_scoped`).

- Services record events only through `common/audit.py`. It refuses a type that is not declared, a
  field the type does not declare, and an event that lacks a required field.
- The collector applies the same test to what arrives on the stream. An event that fails goes to
  `quarantine/` in the lake bucket, with the reason, and not into a partition.
- `lakectl verify` (rule `H1-taxonomy`) reads the services' source and reports audit calls that the
  taxonomy does not cover. To make that possible an audit call names its type as a string literal
  and its fields as keywords.

## Consequences

The taxonomy directory is part of every function's deployment package
(`adr/0006-functions-and-packaging.md`): a function knows the types that existed when it was
last deployed. A type added to the repository is unknown to the collector, and to the query API's
`type` filter, until those functions are deployed again.

The registry files are read at run time by `common/miniyaml.py`, which understands a subset of
YAML. The gate fails a file that a full YAML parser would read differently.
