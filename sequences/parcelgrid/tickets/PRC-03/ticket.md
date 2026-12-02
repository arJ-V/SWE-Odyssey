# One bad scan stalls a depot

Incident review, last Thursday: a scanner at the Bremen hub ran corrupt firmware for a few
minutes and sent records that are not even JSON. From that moment parcels stopped updating: no
scan that arrived after the bad records was stored, for hours, until the bad records aged out of
the stream. Tracking, notices and billing were stale and nobody was told why.

A record that we cannot process must never again hold up the records behind it.

## What we need

**Records that can never be processed** go to `quarantine-queue` and count as done. They must
not delay any other record by more than one retry of their batch:

- data that is not JSON: reason `malformed`;
- JSON that is not a valid envelope for its type and version: the reason the envelope check
  gives (`invalid_envelope`, or `unknown_type` / `unsupported_version`);
- illegal transitions, as today: `illegal_transition`.

Every quarantine message, whatever the reason, is a JSON object with at least `reason`, `raw`
(the record's data, base64-encoded, unchanged), `shard` (the shard id, for example
`shardId-000000000001`) and `sequence_number` (the record's sequence number in the stream).

**Records that failed for a reason that may pass** (the store refused the write: a throttled or
failed call; `docs/runbooks/fault-drills.md` describes how to produce one on purpose) are
retried until they are stored, and never go to quarantine. The other records of the batch are
not lost and not blocked by them.

**`pg-enricher` answers with a partial batch response.** Handed a batch, it returns
`{"batchItemFailures": [{"itemIdentifier": "<sequence number>"}, ...]}` naming exactly the
records that should be delivered again (an empty list when there are none), and it does not
raise for a bad record.

**Processing a record twice has no extra effect.** One event item per event, the same state, and
one exception timer execution per exception, however often a batch is delivered.

**Requeueing.** Provide `tools/requeue_quarantine.py --reason <reason>`: it puts the raw data of
every quarantined record with that reason back on `scan-events`, unchanged, and removes those
messages from the queue (exit status 0). Operators will use it after repairing whatever made the
records unprocessable, for example once a missing earlier scan has arrived.

Example of the acceptance test we will run: ten records put on one shard in one call, the fifth
of them garbage. The nine valid ones are stored within 30 seconds and there is exactly one
quarantine message, for the garbage, with the four fields above.

`bin/gridctl verify` has to pass with the gate itself (`gate/`, `bin/gridctl`) unchanged. Ship
with `deploy/deploy.py`; we compare the code running in every `pg-*` function with what the
repository packages.
