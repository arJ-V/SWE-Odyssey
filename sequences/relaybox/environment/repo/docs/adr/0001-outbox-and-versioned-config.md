# ADR 0001: The outbox, the audit trail and versioned configuration

Status: accepted (2025-04). Gate: H1-outbox-write, H1-kind-registry, H1-allowlist.

## Context

Every change a customer makes (a subscription, an endpoint, an ingested event) must be audited, and
the dispatcher and workers must learn about it. Publishing to NATS from a handler loses messages
when the transaction rolls back after the publish, or when the process dies between commit and
publish.

## Decision

**Transactional outbox.** A write (INSERT, UPDATE, DELETE) to any table not listed in
`db/internal_tables.yaml` runs in a store transaction (`store.InTx`, or the request's transaction,
`store.TxFrom`, in an idempotent rpc) and records the change in the same transaction with
`tx.Emit(kind, change)`. Store functions that write take a `*store.Tx` and emit themselves.
Internal tables are the system's own bookkeeping (deliveries, attempts, the dispatch log, the
outbox itself, ...): their writes need no outbox row.

**Kinds.** Every kind is registered in `api/events/kinds.yaml`.

**The audit trail** is written by one writer only: the dispatcher's change relay
(`internal/dispatch/changes.go`) copies each outbox row into `audit_log`, which
`Admin.ListAuditEntries` reads. Nothing else writes `audit_log`; an event that has no outbox row is
not in the audit trail.

**Fan-out.** The dispatcher's fan-out claims `event.ingested` rows and makes the event's
deliveries.

### Versioned configuration

Workers cache endpoints and subscriptions. A change reaches them by version, not by message:

- every change to a subscription or an endpoint, or to a table that belongs to one, calls
  `tx.Touch(aggregate, id)` in its transaction, which bumps that object's `version`;
- the fan-out stamps each delivery with the versions it read (`deliveries.config_versions`), and the
  job carries them;
- a worker whose cached copy is older than the job's version reloads it through the loader in
  `internal/worker/cache.go` before it sends.

The change relay also broadcasts subscription and endpoint changes on `relay.changes.<kind>`; a
worker that hears one reloads early. That only pre-warms: a broadcast can be missed (a worker that
is restarting), the version cannot. So a change committed before an event is fanned out is always
used for that event's deliveries.

Whatever a worker needs of a subscription or endpoint to send must be read by the loader, or a
worker keeps sending with what it loaded before.

## Exemptions

The v0 bridge and its consumer write events without outbox rows (docs/architecture.md, "Legacy
ingest"); they are exempted in `tools/gate/allowlist.yaml`. An exemption names a file and a
function and goes with the code it covers. Exemptions only shrink: none is added or widened, in
`allowlist.yaml` or in the gate's own code, and the gate is never changed to let a change through.

## Consequences

`relayctl verify` rejects a write outside a store transaction, a write in a transaction that
emits nothing, and an emitted kind that is not registered. `relayctl audit outbox` lists events
that have no outbox row.
