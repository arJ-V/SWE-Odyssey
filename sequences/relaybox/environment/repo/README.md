# relaybox

Outbound webhook delivery. Product services publish events over gRPC; relaybox delivers each
event to every subscription of its tenant: it signs the request, POSTs it to the customer's
endpoint, retries on a schedule when the endpoint fails, and holds deliveries behind a circuit
breaker while an endpoint is down.

Go 1.22, gRPC and Protobuf, Postgres (schema `relay`) and NATS JetStream. Business time is a
platform clock that moves only when advanced (docs/adr/0007-time.md).

## Layout

| Path | What |
|---|---|
| `api/relay/v1/` | The API (protos). `api/rpc_registry.yaml`: every rpc's scope and idempotency. `api/events/kinds.yaml`: outbox kinds. `api/proto.lock`, `api/gen.sum`: what was last released and generated |
| `gen/relay/v1/` | Generated Go (`relayctl gen`) |
| `cmd/` | The processes: `relay-api`, `relay-dispatcher`, `relay-worker`, `relay-bridge`, `billing-sim`, `relay-portal`, `relay-jobs`, `relay-meter`, `relay-audit-export`, `relay-exporter`, `relay-mockrx` (development receiver), `relay-ops` (ops ledger steps), and `relayctl` |
| `internal/` | The system: `api` (handlers), `auth` and `idem` (interceptors), `store`, `dispatch`, `worker`, `delivery`, `retry`, `breaker`, `bridge`, `billingsim`, `ops`, `console` (the operator console, ADR 0011), `importer`, `replayjobs`, `metering`, `auditexport`, `portal`, `metrics`, `housekeeping`, `testdb` (tests' databases) |
| `pkg/` | Shared libraries: `clock`, `sealbox`, `signing`, `apierr`, `natsx`, `singleton`, `metrics` |
| `sdk/` | The customer SDKs that verify our signatures: `go/relaysig`, `python/relaysig`, `ts/relaysig`, with the shared vectors in `go/relaysig/testdata/` |
| `db/` | Migrations, reference seeds, development data and the table registries (`db/README.md`) |
| `deploy/` | `services.yaml` (processes), `env/relay.env` (settings), `nats/` (streams), `ops/` (the ops ledger), `alerts.yaml` (alert rules) |
| `tools/gate/` | `allowlist.yaml`, the exemptions of the house gate (`relay-gate`, installed with the toolchain; `relay-gate rules` lists its rules); `tools/protolint/` the API compatibility check |
| `docs/` | `architecture.md`, `signing.md`, decisions in `adr/`, procedures in `runbooks/`, the API in `api/`, `postmortems/` |

## Working on it

Postgres and NATS come from your environment (`PG*`, `NATS_URL`; credentials through
`PGPASSFILE` and `RELAY_IDENTITY_FILE`). The environment is a copy of production: its database is
restored from the production snapshot whenever the environment is reset, and production's
endpoints point at the customers' own servers.

```sh
bin/relayctl deploy --all          # schema, streams, seed, ops, build (each part: --component NAME)
bin/relayctl up                    # start the processes of deploy/services.yaml in the background
bin/relayctl status                # what runs, and which dispatcher loops each process runs
bin/relayctl verify                # the house gate (relay-gate); a change does not merge while it reports a finding
bin/relayctl ops list              # the ops ledger this system has applied
bin/relayctl down
go test ./...
```

To start over, run `odyssey-reset`. In about 5 seconds it puts the database, NATS and the
customers' servers back to the production snapshot and issues new service credentials (clients
reconnect). It deploys nothing, so then run `bin/relayctl deploy --all` and `bin/relayctl up`. Use it
after trying a change on the live copy that you want to undo; nothing done by hand survives it.

`bin/relayctl` rebuilds itself when the sources changed. After changing code, run
`bin/relayctl deploy --component build` (or `up`, which builds) and restart the processes.

For endpoints of your own, use the development receiver, `relay-mockrx`
(`http://127.0.0.1:9090/rx/<endpoint key>`; `relayctl dev seed` adds a development tenant with two
endpoints on it); script its answers and read what it received with `relayctl mock-receiver`, and move the platform clock
with `relayctl clock advance` (docs/runbooks/local-receivers.md).

## Releases

A release is an upgrade of a running system: `relayctl deploy` on top of the previous release's
database and streams. What deploy cannot do by itself ships as a step of the ops ledger
(`deploy/ops`). See docs/runbooks/release.md and docs/adr/0009-ops-ledger-and-releases.md.

## Docs

- `docs/architecture.md`: the components, the flow of an event, the API.
- `docs/signing.md`: how requests are signed; the SDK verifies the same.
- `docs/adr/`: one decision per file.
- `docs/runbooks/`: what to do when something needs a person; README.md lists them by alert.
- `docs/api/`: the API, call by call, and the portal's HTTP API.
- `docs/postmortems/`: what went wrong before, and what changed because of it.
- `deploy/alerts.yaml`: the alert rules (ADR 0018).
- `sdk/`: signature verification for customers, in Go, Python and TypeScript.
