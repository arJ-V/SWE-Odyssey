# Postmortem 2025-10-14: support tickets read as missing for nine days

Status: closed. Severity: 3 (a feature wrong, no customer impact). Author: feature-store on-call.

## What happened

The support desk's release of 2025-10-05 renamed the ticket event's `category` field to `topic`.
Nothing in the store failed: ingest stores whatever fields the batch carries, the staging view read
`category`, found NULL, and `customer_support_tickets_90d@1` kept counting tickets, so its values
looked right. The breakage was in a draft feature (`customer_payment_tickets_30d`, never published)
that filtered on the category: it read zero for everyone, and its author noticed in review on
2025-10-14.

## Why it took nine days

- No check compared what landed with what the producer had promised. The field list lived in
  `docs/landing.md`, which the producer's team did not know about.
- The published feature did not read the field, so no parity check or monitor could see it.

## What we changed

- Landing contracts (ADR 0014): every source has a contract file owned by the producer, and the
  nightly report names missing fields and unknown values the morning after a release.
- `docs/landing.md` now points producers at their contract.
- The staging view reads `topic` (migration 2025-10-15); the draft feature was rebuilt on it.

## What went well

The published features were unaffected because none filtered on the field; ingest storing whole
events meant no data was lost.
