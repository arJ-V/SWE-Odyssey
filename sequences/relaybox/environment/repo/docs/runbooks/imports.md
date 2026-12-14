# Runbook: a tenant's history import

`Events.Import` stores a tenant's past events (ADR 0017). Imports are usually run by the customer
with the SDK; support runs them with `relayctl import file` when a customer sends a file.

## Before

- **Agree the size and the timing.** An import's events become due as they are stored, and their
  deliveries are dispatched like live ones, at the tenant's share (ADR 0002). Tens of thousands of
  events mean the tenant's receivers get that many requests over the next hour or two: the customer
  must expect them.
- **Check the receiver can take it.** A receiver that slows down under the import's load will open
  its breaker (ADR 0004).
- **Pick an import id** that says what it is (`acme-2025-orders`), so the list makes sense later.

## Run

```sh
relayctl import file --tenant t-acme --file orders.jsonl --id acme-2025-orders
relayctl import list --tenant t-acme
relayctl import note acme-2025-orders "orders 2025-01..2025-12, case 4410"
```

The file is JSON lines: `{"type": "order.created", "occurred_at": "2025-03-01T10:00:00Z", "data": {...}}`.
The command sends batches of 500 and waits out the pace the API reports (200 events a second after a
burst of 2,000). It can be run again with the same `--id`: the batches that went through are not
stored again.

## While it runs

```sh
relayctl top                 # the tenant's share of dispatches rises with the import's deliveries
relayctl fairness-report     # everyone else keeps their share
```

If other tenants stop getting webhooks while an import runs, that is not the import's doing: imports
are paced on storage, and dispatch shares are ADR 0002's. Follow docs/runbooks/backlog.md.
