# ADR 0003: Dead letters

Status: accepted (2025-10). Changelog at the end.

## Context

A record that can never be landed must not stop the records behind it, and must not disappear:
someone has to be able to see it, understand it, and decide what to do. Before this ADR each
consumer logged and skipped, and customer service had no way to find a lost order.

## Decision

1. **One dead-letter topic per consumer group**: `dlq.<group>` (`topics.DLQ(group)`), one
   partition, retention off. Every such topic is listed in `deploy/dlq.yaml`; deploy creates it
   and `sy-audit` indexes it into `dead_letters`, which the API serves
   (`GET /v1/dead-letters?group=`).
2. **A letter is the original record**: its key and value bytes unchanged, so it can be redriven
   exactly. The envelope is in headers:

   | Header | Value |
   |---|---|
   | `sy-origin-topic` | the record's topic (without namespace) |
   | `sy-origin-partition` | its partition |
   | `sy-origin-offset` | its offset |
   | `sy-reason` | `invalid`, `undecodable` or `late` |
   | `sy-error` | what the consumer saw, as text |
   | `sy-consumer` | the service that dead-lettered it |
   | `sy-dead-at` | when (RFC 3339, UTC) |

3. **Reasons.** `invalid`: the record decodes but breaks a rule of its contract (a negative total,
   an unknown currency). `undecodable`: the record cannot be decoded at all. `late`: an event-time
   window it belongs to has closed (ADR 0004).
4. **Only `pkg/dlq` produces letters** (`dlq.Writer.Send`). Send waits for the broker's
   acknowledgement; the runner marks the record's offset only after Send returned without error.
   A record is never committed past before its letter is safe.
5. **Redrive** (`streamctl dlq redrive <group>`) re-produces letters to their origin topic, for
   reasons other than `late`.
6. **Retired groups keep their letters.** When a consumer is retired, its entry in
   `deploy/dlq.yaml` stays with `retired: true`; the topic is never deleted.

Envelope v1 (until 2026-09) used `x-origin-topic`, `x-origin-partition`, `x-origin-offset`,
`x-error` and `x-consumer` and had no reason. `streamctl inspect-dlq` and `sy-audit` read both; v1
letters are indexed with reason `invalid`.

## Gate

| Rule | What it checks |
|---|---|
| `H3-dlq-path` | no record is produced to a `dlq.` topic outside `pkg/dlq` |
| `H3-dlq-registry` | every service that dead-letters declares `dlq: true` and its group is in `deploy/dlq.yaml` |

## Changelog

- 2025-10: first version (envelope v1).
- 2026-09: envelope v2 (`sy-*` headers and a reason).
