# ADR 0005: The landing protocol

Status: accepted (2025-02)

## Decision

Producers deliver events in batches to `$FEATURELY_LANDING/<source>/`: the batch's events in
`batches/<batch_id>.jsonl`, then one line appended to `manifest.jsonl`:
`{"seq", "batch_id", "landed_at", "events"}`.

- `seq` is assigned by the producer, per source.
- `landed_at` is set when the line is appended; it never decreases down a manifest.
- A producer that retries may append a batch after one with a higher `seq`.
- A redelivery appends the same `seq` and `batch_id` again, later. Consumers of the landing area use
  each batch id once.
- A batch may carry events days older than itself (a producer catching up after an outage).
- Batches are immutable once their manifest line is written.

The offline store ingests by batch id at a batch's first landing (`featurely/offline/ingest.py`);
the streaming consumer applies each batch id once (ADR 0007). docs/landing.md describes the events.

## Consequences

- What the store knew at any instant is a function of the manifests: the batches whose `landed_at`
  is before it (ADR 0002).
- Nothing deletes or rewrites an event upstream: a cancellation or a refund is a new event.
