# Contributing to relaybox

## Before you open a change

```sh
go build ./... && go vet ./... && go test ./...
relayctl verify                 # the house gate; a change does not merge with a finding
relayctl deploy --rehearse HEAD # the upgrade from the last commit to your tree, on a copy of production
```

Database tests run when `RELAY_TEST_DATABASE_URL` is set (docs/runbooks/development.md). Run them for any
change under `internal/` that touches SQL.

## The gate

`relayctl verify` runs `relay-gate`, installed with the toolchain (`relay-gate rules` lists the rules with
their full text). Each rule enforces a decision; when one fires, read the decision before working around
it. An exemption (`tools/gate/allowlist.yaml`) names a rule, a file, a function and a reason, and is a
debt: it goes when the code it covers goes, and none is added or widened without the owning team's
review.

| Rule | Decision | What it refuses |
|---|---|---|
| H1-outbox-write | ADR 0001 | a write to a table that is not internal, outside a store transaction or without an outbox row in it |
| H1-kind-registry | ADR 0001 | `tx.Emit` of a kind not in `api/events/kinds.yaml` |
| H1-allowlist | the gate | an exemption that names nothing, or that is not needed |
| H1-console-write | ADR 0011 | a write to `plans` or `tenant_quotas` outside `internal/console`, or a `sql` ops step writing either |
| H2-proto-compat | ADR 0005 | an API change that breaks `api/proto.lock` (a removed field, a renumbered one) |
| H2-gen-stale | ADR 0005 | generated code that does not match its sources (`relayctl gen`) |
| H2-rpc-registry | ADR 0005 | an rpc without an entry in `api/rpc_registry.yaml`, or an entry without an rpc |
| H2-idem-tx | ADR 0005 | an idempotent rpc's handler that does not write in the interceptor's transaction |
| H2-idem-secret | ADR 0005, 0008 | an idempotent rpc whose response holds a secret and is not stored sealed |
| H3-send-path | ADR 0003 | an HTTP request to a receiver from anywhere but `internal/delivery.Sender` |
| H3-vectors | docs/signing.md | `pkg/signing` or an SDK that does not reproduce the shared vectors |
| H4-breaker-gen | ADR 0004 | `internal/breaker/table_gen.go` out of date with `machine.yaml` |
| H4-breaker-write | ADR 0004, 0015 | a write to `endpoint_breakers` outside `internal/breaker`, or to `breaker_policies` outside the console |
| H5-claim-path | ADR 0002 | a query selecting dispatchable deliveries outside `internal/dispatch/claim.go` |
| H5-dispatch-log | ADR 0002 | publishing a delivery job without its dispatch log row |
| C1-clock | ADR 0007 | `time.Now` and friends outside `pkg/clock`; `now()` in SQL |
| C3-sealed | ADR 0008 | a sealed column written with anything but `sealbox.Seal`'s output |
| C4-migrations | db/README.md | a migration whose name, number or checksum is wrong, or that writes rows |
| C9-ops | ADR 0009 | an ops step that is malformed, reuses a number or edits a released step |

## Code

- Go 1.22, the standard library first. A new module dependency needs a reason in the change's
  description and is added to the image's warm module cache.
- Errors to API callers go through `pkg/apierr`; internal errors are wrapped with what was being done
  (`fmt.Errorf("sink %s token: %w", ...)`), never logged and returned both.
- Business time is `clock.Now()`; real time is `clock.Real()` (ADR 0007).
- SQL is written in the package that owns the table. Keep it readable: one clause per line for anything
  longer than a line.
- A comment says why, and the doc comment of an exported name says what it is for. A package's doc
  comment says what the package is and which decision it implements.

## Tests

- Unit tests for logic that has no database (`*_test.go`), database tests through `internal/testdb`
  (`*_db_test.go`), integration tests of the API over `bufconn` (internal/api).
- A test sets time with `clock.Use`. The platform clock only moves forward within a test binary.
- A test that needs a receiver uses `httptest`; the SDKs' tests read the shared vectors.

## Changes that need more than code

| Change | Also |
|---|---|
| a table | a migration, `relayctl migrate sum`; `db/internal_tables.yaml` if it is bookkeeping; `db/sealed.yaml` if it holds a secret |
| a row change on every system | an ops step (`deploy/ops`), never a migration (ADR 0009) |
| an rpc | the proto, `relayctl gen`, `api/rpc_registry.yaml`, `relayctl proto-lint --update`; docs/api/ |
| an outbox kind | `api/events/kinds.yaml` |
| a process | `deploy/services.yaml`; its lease row in `db/seed/singletons.sql` if it holds one; an alert for "no progress" |
| the signing format | vectors first (`tools/vectorgen`), then `pkg/signing` and all three SDKs |
| what the Sender sends | the portal's attempt viewer (ADR 0019) |
| a metric an alert uses | `deploy/alerts.yaml`; the alerts test checks the metric exists |

## Review

Two approvals for anything under `internal/dispatch`, `internal/breaker`, `internal/delivery`,
`pkg/signing` and migrations; one elsewhere. The reviewer runs the rehearsal for changes with a
migration or an ops step.
