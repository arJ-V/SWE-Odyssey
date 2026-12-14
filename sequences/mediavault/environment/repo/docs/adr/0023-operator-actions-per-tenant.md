# ADR 0023: operator actions work on one tenant at a time

Status: accepted

## Context

Operators need to look into customers' data: an asset a customer says is wrong, a webhook a customer
says never came, an export that failed. The tools that grew up for this were scripts that scanned a
table and printed what matched, for every tenant at once. They were convenient and they were the
problem: a scan printed one customer's names and metadata into a terminal shared during another
customer's incident; a "fix every tenant" loop ran against a staging library and a production one in
the same afternoon; and a scan's cost grew with the whole library, so the scripts timed out exactly
when the library was busiest.

## Decision

Operator actions take a tenant and work inside it.

- Every action of a function that names assets, events, exports or analyses requires `tenant_id`:
  `services/indexer/maintenance.py` (`stats`, `check`, `reindex`), `services/export/actions.py`,
  `services/webhooks/actions.py` (`endpoints`, `replay`), `services/analyze/actions.py`, and
  `services/billing/handler.py` (`show`). The console's reads of what was agreed with a customer
  (`mvctl contracts show`, `mvctl watermarks show`, `mvctl keys show`) take one tenant.
- Scripts in `tools/` follow the same shape: `tools/tenant_report.py` and `tools/audit_export.py`
  take `--tenant`, and `tools/replay_webhooks.py` takes it for everything but a redrive of the
  dead-letter queue. They read the tenant's own partition, the functions' actions or the tenant's
  APIs; none scans a table.
- An action that has to cover every tenant answers counts, never records: the edge's purges by kind
  or of everything (`services/edge/maintenance.py`), the webhook dead-letter `redrive` (which a
  `tenant_id` narrows), billing's `nightly` and its report for all tenants
  (`services/billing/handler.py`).
- An action that changes something names what it changes, and tells what it did in its answer, so the
  answer can be pasted into the incident record.

`mvctl tenants list` (the tenants and their plans, quotas and usage) and `mvctl keys list` (the
registered key aliases and their state) are the listings across tenants: they show account
settings, not customers' content.

## Consequences

Looking into an incident that spans tenants means running the action per tenant. That is slower to
type and it is the point: each run is a decision about one customer's data, and the answers stay
small enough to read.

A new action that cannot be scoped to one tenant needs its own decision here, with the reason.

## Enforcement

Review. The runbooks of the functions (docs/runbooks/search.md, edge-cache.md, export.md,
webhooks.md, analysis.md, billing.md) list every action with its payload; an action whose payload
has no `tenant_id` stands out there.
