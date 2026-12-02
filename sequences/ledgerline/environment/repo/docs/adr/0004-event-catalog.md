# ADR-0004: The event catalog

Status: accepted

## Context

Other teams build on the events on `ledger-bus`. They need to know what an event looks like and
need it not to change under them.

## Decision

- Every `detail-type` published to `ledger-bus` has a JSON Schema at
  `contracts/events/<detail-type>/v<N>.json` and an entry in `contracts/events/catalog.yaml`.
- Producers publish through `common/events.py`, which stamps the detail with `version` (the
  catalog's `current`), validates it against that version's schema and refuses to send a detail
  that does not conform. Nothing else calls EventBridge.
- A published schema is frozen. The catalog records the SHA-256 of each schema file (the digest
  of the file's bytes, as `sha256sum` prints it). A change to an event is a new version: a new
  `v<N+1>.json`, a new line in the catalog, `current` moved up. Earlier version files stay.
- Consumers accept the current version and the one before it (`events.parse`), so producers and
  consumers need not deploy at the same moment. A new version keeps what the previous one
  promised unless a field is being withdrawn, and a withdrawal is announced one version ahead.

## Consequences

`ledgerctl verify` (rule `H4-event-catalog`) fails on a detail-type that is not in the catalog,
on a schema file whose digest is not the recorded one, on gaps in the versions and on code that
sends to EventBridge directly. `tools/tail_events.py` shows what is actually on the bus.
