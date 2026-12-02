# ADR 0005: every change to what is live is a release record and an event

Status: accepted

## Context

"What is running, since when, and who put it there?" used to be answered from chat history.

## Decision

- Every release attempt has one item in the `releases` table from the moment it starts
  (`docs/release-records.md` lists the fields). The record is the source of truth for what
  *should* be live: the newest `succeeded` record of a service.
- Only `pipeline/records.py` reads or writes the table.
- When an attempt ends, the pipeline publishes `ReleaseChanged` on the `sy-events` bus.
- Every event type has a contract, `contracts/events/<DetailType>.v<N>.json`. An event is
  validated against its contract before it is sent and carries the contract version as
  `schema_version`. Fields the contract does not list are refused.
- A published contract is frozen. Consumers of the release log switch on `schema_version`, so
  a new field or a new value of an enumerated field is a new contract version, not an edit.
- `PutEvents` reports a refused entry in its response rather than by raising; the publisher
  checks the response and treats a refused entry as a failure.

## Consequences

`shipctl verify` (rule `H5-records-and-events`) fails when code outside `pipeline/records.py`
uses the releases table, when code publishes an event type (or a version of one) that has no
contract, and when a contract file is malformed or its versions are not 1..N.
