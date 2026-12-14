# sy-audit

Indexes every dead letter of every registered dead-letter topic into `dead_letters`, so customer
service and on call can find a letter without reading Kafka: `GET /v1/dead-letters`, its summary
and a letter by position (docs/api.md, "Dead letters").

| | |
|---|---|
| Group | `audit-indexer` |
| Reads | every topic of `deploy/dlq.yaml` (`topics_from: deploy/dlq.yaml` in its entry), retired entries included |
| Writes | `dead_letters` |
| Dead letters | none of its own |
| Code | `cmd/sy-audit/main.go`, `internal/audit/indexer.go`, `pkg/dlq` (parsing letters) |

## Indexing a letter

- `dlq.Parse` reads the envelope from the record's headers: v2 (`sy-origin-*`, `sy-reason`, ...)
  or v1 (`x-origin-*`, no reason; indexed as `invalid`). The row keeps which envelope it was
  (`dead_letters.envelope`).
- The row's key is the letter's own position (`dlq_topic`, `dlq_partition`, `dlq_offset`);
  indexing a letter again leaves the row as it is (`ON CONFLICT DO NOTHING`). Replays of this group
  are always safe.
- Topic names are stored without a sandbox's namespace, as the API and `inspect-dlq` show them.
- A record on a dead-letter topic without envelope headers was not written by `pkg/dlq`; it is
  skipped (not indexed) and stays visible to `inspect-dlq`.
- The letter's value and key are not copied into the table: the index points at the letter, and
  `inspect-dlq` or `inspect --decode` on the origin topic shows the contents to whoever needs them
  (ADR 0018, point 5).

## Which topics

sy-audit reads the topic list from `deploy/dlq.yaml` at start. A new consumer that dead-letters
adds its entry there in the same release (gate rule `H3-dlq-registry`); sy-audit picks the new
topic up when it is restarted after the deploy that created the topic. A retired entry stays
(ADR 0003, point 6), so the letters of a retired consumer stay indexed and listed.

## Operating it

- Is it behind? `bin/streamctl lag audit-indexer`; `bin/streamctl dlq stats` compares each topic
  with the index (`indexed N of M`).
- Index everything again (after restoring `dead_letters`, or a change to how letters are indexed):
  the `reindex-dead-letters` operation (`sy-ops`, through a `go` ledger step) reads every
  registered topic from its start and leaves rows already indexed as they are.
