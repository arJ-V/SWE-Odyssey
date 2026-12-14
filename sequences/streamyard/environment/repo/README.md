# streamyard

The streaming layer of the marketplace's data platform team: the **topic contracts** (Avro, in the
shared schema registry) for orders, refunds and payments, and the **consumers** that land events in
Postgres for the dashboards, customer service and finance.

- 40 stores in the UK, Ireland, Germany and the Netherlands; five warehouses; web and app checkout,
  store tills and self-service kiosks.
- Redpanda (Kafka API and its built-in schema registry) and Postgres 17. Everything is Go.
- Other teams produce what we consume: checkout produces `orders.v2` from our contract, payments
  `refunds.v1` and `payments.v1`. See `docs/integrations/`.

## Layout

```
cmd/            one main per process (sy-orders, sy-daily, sy-refunds, ...) and streamctl
internal/       the processes' code: sinks, the read API, the finance export, deploy, ops, sandboxes
pkg/            shared plumbing: the consumer runner, codec, registry, dead letters, topics, event time,
                stores, Kafka and Postgres clients, the ops ledger, money, metrics
schemas/        our contracts, one file per registered version, and their lock (ADR 0001)
gen/avro/       generated types (streamctl gen; ADR 0016)
topics/         topics/topics.yaml: the topics we own or read
db/             migrations (schema only) and seed data
deploy/         services.yaml (the processes), dlq.yaml, pipelines.yaml, alerts.yaml, ops/ (the ledger)
docs/           architecture, the API, ADRs, runbooks, postmortems, integrations
tools/gate/     the house gate's allowlist
```

## Working on it

- `bin/streamctl help` lists the commands. Everything that changes the deployed environment ships
  through `bin/streamctl deploy` (ADR 0005); `bin/streamctl verify` runs the house gate.
- Work in progress runs in a sandbox, never in a production consumer group:
  `bin/streamctl sandbox create` (ADR 0006, docs/runbooks/sandbox.md).
- `go test ./...` runs the unit tests (consumers against franz-go's in-memory cluster).
- The credentials the platform issues are in `$SY_CREDENTIALS`; `psql` and `rpk` work as they are.

## Where things are written down

| What | Where |
|---|---|
| How the pieces fit | docs/architecture.md |
| The read API | docs/api.md |
| The house rules and why | docs/adr/ (0001-0016) |
| How to operate it | docs/runbooks/ |
| What went wrong before | docs/postmortems/ |
| What other teams send us | docs/integrations/ |
