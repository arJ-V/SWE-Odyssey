# ADR 0014: Landing contracts

Status: accepted (2026-01)

## Context

Four services land events for us, and each has changed its events without telling us at least once:
a renamed field that every feature then read as missing (postmortem 2025-10-14), a timestamp in
seconds that put a day of sessions in 1970 (2025-12-03). Nothing checked what landed against what
the producer had promised, so we found out from a model's drift weeks later.

## Decision

- **One contract per source**, `docs/contracts/<source>.yaml`, owned by the producing team (the
  `owner` field; changes need their review and ours). It lists the fields every event carries
  (`common`), the fields each event type adds (`types`), and optional cross-field `rules`. Field
  types are string, int, epoch_ms, float and bool, with `enum`, `pattern`, `min` and `max`.
- **Checking is a report, not a gate.** `bin/featctl contracts report` checks the batches first
  landed in a period (default: the last seven days) and lists every violation by source, event type,
  field and kind; the `contracts-nightly` job mails each owner their part. Ingest and the consumer
  never refuse an event for its shape: a feature that cannot use an event treats it like any other
  bad input, and the report is how the owner hears about it.
- **Values are shown only where they are enum-like** (`unknown_value`, `unknown_type`). Other kinds
  never echo a value, so a report can be mailed outside the team.
- **The report reads batch files**, which carry the whole event as the producer wrote it; a batch
  whose file it cannot read is listed as unchecked. It never reads the offline store.
- **Contracts are about shape only.** How often an event counts, and when two events are the same,
  is the landing protocol's (ADR 0005).
- `bin/featctl contracts check BATCH_ID` checks one batch and exits 1 on a violation, for producers'
  CI; `bin/featctl contracts show SOURCE` prints a contract.

## Consequences

- A producer's change shows up the next morning as a named violation, with the batches it started in.
- Contracts can lag the producers: a value the report flags may be a legitimate new one. The fix is a
  reviewed change to the contract, and whatever features read the field may need one too.
