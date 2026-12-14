# Architecture

## The flow

```
 checkout ──orders.v2──────────┬─> sy-orders ─────> orders, order_lines ──┐
 (tills, kiosks, web, app)     ├─> sy-daily  ─────> store_daily_totals ───┤
                               └─> (other teams' groups: search, ...)     │
 kiosks ───orders.json───────────> sy-kiosk-json ─> orders ───────────────┤
 payments ─refunds.v1────────────> sy-refunds ────> refunds ──────────────┼─> sy-api (read API)
          ─payments.v1───────────> sy-payments ───> payments ─────────────┤   sy-finance-export
 every consumer's dead letters ──> sy-audit ──────> dead_letters ─────────┘
```

Each consumer is a Go process built from `cmd/`, running one consumer group (deploy/services.yaml)
on the house runner (`pkg/consume`, ADR 0002). Records are decoded only through `pkg/codec`
against our contracts (ADR 0001). What a consumer cannot land goes to its group's dead-letter topic
(ADR 0003). Postgres tables are derived data: `streamctl verify-sink` compares a table with its
topic, `streamctl replay` re-delivers a range (ADR 0009).

## State and where it lives

| State | Where | Changed by |
|---|---|---|
| Contracts | the registry; `schemas/` and its lock | deploy's `schemas` component |
| Topics, their configs | Redpanda; `topics/topics.yaml` | deploy's `topics` component, ops steps |
| Consumer group offsets | Redpanda | the consumers; ops steps (`group.seek`); `streamctl replay` |
| Tables | Postgres, schema `sy` | migrations (schema), consumers (rows), ops steps (repairs) |
| The ledger | `ops_applied` | deploy's `ops` component |
| Paused services | `service_state` | ops steps (`service.pause`, `service.resume`) |

## Processes

| Process | Group | Reads | Writes |
|---|---|---|---|
| sy-orders | orders-sink | orders.v2 | orders, order_lines; dlq.orders-sink |
| sy-kiosk-json | orders-json-sink | orders.json | orders (source kiosk-json); dlq.orders-json-sink |
| sy-daily | store-daily | orders.v2, orders.json | store_daily_totals |
| sy-refunds (2 replicas) | refunds-sink | refunds.v1 | refunds |
| sy-payments | payments-sink | payments.v1 | payments; dlq.payments-sink |
| sy-audit | audit-indexer | every topic of deploy/dlq.yaml | dead_letters |
| sy-api | | Postgres | HTTP on 127.0.0.1:8300 (docs/api.md) |
| sy-finance-export | | Postgres | export files, finance_export_runs |

`streamctl up` starts them from `build/` (skipping services a ledger step paused) and `streamctl
status` shows them.

## Time

Event time is the payload's `occurred_at` (ADR 0004). Daily figures are by store-local day, in the
store's zone from `pkg/stores`. Windows close on per-partition watermarks plus grace.

## Releases

A release is an upgrade of what is deployed (ADR 0005): `streamctl deploy` runs, in order, schemas
(register the versions the registry lacks), topics (create and align ours, check others'), migrate
(pre-phase ops steps, then migrations), seed (reference data), ops (the ledger's pending steps) and
build. `streamctl deploy --rehearse <ref>` rehearses it on a sandbox.

## Shared packages

Every process is a thin `main` over the same packages; a rule that holds for one consumer holds for
all of them because it lives here.

| Package | What it is | ADR |
|---|---|---|
| `pkg/consume` | the runner: `Run`, `RunTx` (`sink_offsets`), `Bootstrap`, `Permanent`; `consumetest` for tests | 0002 |
| `pkg/codec` | the wire format, `Reader[T]` resolving every writer schema against our reader, the writer-schema cache, the strict walk of a body | 0001 |
| `pkg/registry` | the registry client, `check-schemas`, the lock, the offline history check | 0001, 0016, 0025 |
| `pkg/dlq` | dead letters: `Writer.Send`, `Parse` (both envelopes), the registry of dead-letter topics, counts | 0003 |
| `pkg/topics` | logical names, namespaces, `topics/topics.yaml`, `deploy/services.yaml` | 0006 |
| `pkg/eventtime` | event time, store-local days, watermarks, `deploy/pipelines.yaml` | 0004 |
| `pkg/stores` | the store and warehouse directory, zones | 0012 |
| `pkg/kafkax` | clients for the issued identity, producer options, admin helpers (offsets, lag), ACL checks | 0014, 0023 |
| `pkg/pg` | the pool, transactions with options, error classes, advisory locks | 0020, 0021 |
| `pkg/ledger` | ops steps: loading, phases, the deploy plan, the lint | 0005, 0024 |
| `pkg/money` | minor units, totals per currency, decimal parsing | 0007 |
| `pkg/metrics` | counters, gauges, histograms, the exposition, alert checks | 0013, 0022 |

`internal/procs` starts every process (ADR 0017); `internal/streamctl`, `internal/deploy`,
`internal/sandbox`, `internal/verifysink` and `internal/ops` are the tools (docs/runbooks/streamctl.md).

## Tools and who uses them

- **People and on call**: `bin/streamctl` (docs/runbooks/streamctl.md). The commands that only
  look never change anything (ADR 0027); those that change something leave a record.
- **Releases**: `streamctl deploy` with its components, the ledger, and `sy-ops` for `go` steps
  (docs/services/sy-ops.md).
- **Dashboards and customer service**: the read API (docs/api.md, docs/services/sy-api.md).
- **Finance**: the daily export and its checks (docs/services/sy-finance-export.md).
- **Monitoring**: each process's metrics and `deploy/alerts.yaml` (ADR 0013, 0022;
  docs/runbooks/alerts.md).

## Where things are written down

| Question | Where |
|---|---|
| What is the rule, and why? | docs/adr/ (0001-0028) |
| What does this process do? | docs/services/ |
| How do I ...? / Something is wrong | docs/runbooks/ (alerts.md and on-call.md first) |
| Has this happened before? | docs/postmortems/ |
| What does another team send us? | docs/integrations/ |
| What does this table hold? | db/README.md, then the migration that made it |
| What does this word mean here? | docs/glossary.md |
| I am new | docs/onboarding.md |
