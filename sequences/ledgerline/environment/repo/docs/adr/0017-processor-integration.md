# ADR-0017: The card processor

Status: accepted (2025-09; notifications added 2026-02)

## Decision

- The processor knows a payment by its charge id (`ch_...`). Checkouts send it with the capture
  as `processor_ref`; the ledger keeps it on the capture's transaction and entries and can find a
  capture by it (`common/processor.py`, index `by_processor_ref`).
- **Settlement reports.** The processor drops a daily CSV report into
  `s3://ll-processor-inbound/reports/`; `ll-processor-files` matches each charge to its capture
  and records the result in `processor_recon` (docs/runbooks/processor.md).
- **Notifications.** The processor sends event notifications to the SQS queue
  `ll-disputes-inbound`, owned and set up by payments integrations. Each notification is JSON:
  `id` (the notification's own id), `type` (`dispute.opened`, `dispute.won`, `dispute.lost`, ...),
  `livemode`, `created`, and `data.object`, the dispute: its own `id`, the `charge`, the
  disputed `amount` in minor units, `currency` (lower case), `reason` and `status`.
- As the processor documents them, notifications are delivered **at least once and in no
  particular order**: the same notification may arrive again, and a later stage of a dispute may
  arrive before an earlier one. Notifications with `livemode: false` come from the processor's
  test mode (integration tests, sandbox merchants) and must never change our books.

## Consequences

Anything that consumes notifications must be idempotent per notification and must not assume
order. `bin/ledgerctl disputes inbox` shows what is waiting without consuming it.
