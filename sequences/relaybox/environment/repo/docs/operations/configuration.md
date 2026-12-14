# Configuration

Every process reads `deploy/env/relay.env` (unless the variable is already set) and the `env` of its
entry in `deploy/services.yaml`. Database credentials come from the environment (`PG*`,
`PGPASSFILE`), NATS's from `RELAY_IDENTITY_FILE`.

## Shared

| Variable | Default | What |
|---|---|---|
| `RELAY_INSTANCE` | set by `relayctl up` per replica | the process's name: in logs, leases, the dispatch log |
| `RELAY_SEAL_KEY` | (required) | 64 hex digits: the key sealed values are encrypted with (ADR 0008) |
| `RELAY_HTTP_TIMEOUT` | `2s` | how long a receiver has to answer one request (the Sender) |
| `RELAY_METRICS_ADDR` | unset | serve the process's own metrics here (ADR 0018); none when unset |

## relay-api

| Variable | Default | What |
|---|---|---|
| `RELAY_API_ADDR` | `127.0.0.1:7400` | the gRPC listener |
| `RELAY_IMPORT_RATE` | `200` | events per second an import may store on average (ADR 0017) |
| `RELAY_IMPORT_BURST` | `2000` | an import's burst; at least 500 (a full batch) |

## relay-dispatcher and relay-worker

| Variable | Default | What |
|---|---|---|
| `RELAY_MAX_IN_FLIGHT` | `64` | deliveries one dispatcher process may have in flight (ADR 0002) |
| `RELAY_FAIR_QUANTUM` | `10` | fair mode: deliveries per unit of weight per cycle |
| `RELAY_LEASE` | `30s` | how long a dispatched delivery is leased before the sweep takes it back |
| `RELAY_ACK_WAIT` | `10s` | how long NATS waits for a worker's acknowledgement before redelivering a job |
| `RELAY_WORKER_GOROUTINES` | `4` | concurrent sends per worker process |

## relay-portal

| Variable | Default | What |
|---|---|---|
| `RELAY_PORTAL_ADDR` | `127.0.0.1:7600` | the HTTP listener |
| `RELAY_PORTAL_ORIGINS` | none | dashboard origins allowed to call from a browser, comma-separated |

## relay-jobs, relay-meter, relay-audit-export, relay-exporter

| Variable | Default | What |
|---|---|---|
| `RELAY_REPLAY_RATE` | `20` | replay jobs: requests per second per job (ADR 0016) |
| `RELAY_METER_GRACE` | `2h` | how long after its end a platform day closes (ADR 0012) |
| `RELAY_METER_FINANCE_URL` | none | where closed days go; none keeps them pending |
| `RELAY_METER_FINANCE_SECRET` | none | the secret finance verifies exports with |
| `RELAY_AUDIT_EXPORT_BATCH` | `200` | entries per audit batch (ADR 0013) |
| `RELAY_EXPORTER_ADDR` | `127.0.0.1:9464` | relay-exporter's listener |
| `RELAY_EXPORTER_EVERY` | `10s` | how often relay-exporter reads the database |

## Tools

| Variable | What |
|---|---|
| `RELAY_OPS_KEY` | the platform key `relayctl` calls the API with (key-ops) |
| `RELAY_TEST_DATABASE_URL` | where database tests make their schemas (docs/runbooks/development.md) |
| `RELAY_LOADGEN_KEY` | the key `tools/loadgen` ingests with; staging only |

## Live settings are not configuration

The claim mode, dispatch pause, plans, quotas, expedite lanes, breaker policies and keys are rows,
changed through the API, the console or an ops step (ADR 0009, ADR 0011). A setting here is the same
on every system that ships the release; a row is each system's own.
