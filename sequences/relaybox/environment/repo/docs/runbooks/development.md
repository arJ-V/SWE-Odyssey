# Runbook: developing relaybox

## Build and test

```sh
go build ./...
go vet ./...
go test ./...                 # unit tests; database tests are skipped without a database
relayctl verify               # the house gate; also runs the SDKs' suites (H3-vectors)
```

## Database tests

Tests that need Postgres use `internal/testdb`: each test gets its own schema with every migration
and the reference seeds applied, dropped when the test ends. Point them at a Postgres you may create
schemas in:

```sh
export RELAY_TEST_DATABASE_URL="postgres://$PGUSER@$PGHOST:$PGPORT/relay_rehearse?sslmode=disable"
go test ./internal/...
```

Use the rehearsal database or one of your own, never `relay`: the tests create and drop schemas.
A test sets the platform clock with `clock.Use`; the clock only moves forward within a test binary,
so a test that needs an earlier time than another test in the same package uses later dates instead.

## SDK suites

```sh
(cd sdk/python/relaysig && python3 -m unittest discover -s tests -t .)
(cd sdk/ts/relaysig && node --experimental-strip-types --test test/*.test.ts)
(cd sdk/go/relaysig && go test ./...)
```

All three read `sdk/go/relaysig/testdata/vectors.json`. A change to signing adds vectors there
first; the gate fails until `pkg/signing` and all three SDKs reproduce them.

## Running the system

`relayctl up` starts the processes of `deploy/services.yaml`; `relayctl dev seed` adds a development
tenant with two endpoints on the development receiver (docs/runbooks/local-receivers.md). The
growth processes run like the others:

| Process | Listens | Lease |
|---|---|---|
| relay-portal | `RELAY_PORTAL_ADDR` (127.0.0.1:7600) | |
| relay-meter | | `meter` |
| relay-audit-export | | `audit_export` |
| relay-jobs | | `replay_jobs` |
| relay-exporter | `RELAY_EXPORTER_ADDR` (127.0.0.1:9464) | |

Set `RELAY_METRICS_ADDR` per process to see its own metrics.
