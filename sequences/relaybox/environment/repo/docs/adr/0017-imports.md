# ADR 0017: History imports

Status: accepted (2026-02). Code: `internal/importer`, `internal/api/import.go`. API:
`Events.Import`. Tool: `relayctl import`.

## Context

A tenant moving to relaybox wants its integrations to receive the events of its past: orders of the
last year, invoices of the last quarter. Sending them through `Events.Ingest` mixes them with live
traffic, without saying when they happened, and lets one backfill take all the write capacity the
ingest path has.

## Decision

`Events.Import` stores batches of historical events.

- **Like ingest, after storing.** An imported event is stored with its `event.ingested` outbox row
  in the same transaction (ADR 0001), so its deliveries are made by the fan-out and dispatched under
  every dispatch rule (ADR 0002). Nothing about dispatch knows an event was imported.
- **History only.** Every event must have `occurred_at`, at or before the platform clock; the import
  source (`import:<import id>`) goes into `source` unless the caller gives one.
- **Pacing.** An import may store `RELAY_IMPORT_RATE` events per second (200) on average, with
  bursts up to `RELAY_IMPORT_BURST` (2,000). The budget is a token bucket in real time, in the
  import's row, so every `relay-api` process shares it. A batch that does not fit is refused whole
  with `RESOURCE_EXHAUSTED` and a `RetryInfo` saying when it would; clients wait and resend the
  same batch with the same request id (ADR 0005). Pacing protects the write path. It is not a
  dispatch rule: how the import's deliveries share dispatching with other tenants' is ADR 0002's.
- **Batches.** At most 500 events per call, all of one tenant.

## Alternatives considered

- **Throttle the dispatch of imported events.** Would make an import a second class of delivery, with its
  own rules in the claim; the claim already shares dispatching between tenants (ADR 0002).
- **A file upload API.** Large uploads need resumable transfers and storage; batches of 500 with a pace
  are resumable by construction (the same request id twice stores once).

## Consequences

- An import id groups a backfill: `relayctl import list` shows each one's size, the span of history
  it covers and when its last batch came. An import that sees no batch for an hour is shown as
  idle.
- Pacing bounds how fast events are stored, not how fast they are delivered. A tenant importing
  20,000 events has them due within minutes, and their deliveries are dispatched like any others.
