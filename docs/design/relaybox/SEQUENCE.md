# relaybox

<!-- sequence: relaybox | ticket prefix: RB | tool: relayctl -->

| | |
|---|---|
| Sequence id | `relaybox` |
| Ticket prefix | `RB` |
| Tool | `relayctl` |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)), the first pilot on it; requirements in "Platform requirements" below |
| Services (reset every step) | `db`: Postgres 16.4, data on tmpfs; `nats`: NATS 2.10 with JetStream, store on tmpfs |
| App processes | Go 1.22 binaries built from the repository and run in main: `relay-api`, `relay-dispatcher`, `relay-worker`, `relay-bridge`, `billing-sim`, and for development only `relay-mockrx` |
| Language | Go, gRPC and Protobuf (`protoc`, `protoc-gen-go`, `protoc-gen-go-grpc` pinned in the image, module cache warm, `GOPROXY=off`) |
| Time budget | 1800 s per ticket |

Outbound webhook delivery for a SaaS product. Product services ingest events over gRPC; each
event is written together with an outbox row in one transaction. A dispatcher fans each event out
to the tenant's subscriptions, schedules deliveries fairly across tenants and hands them to
workers over JetStream. Workers sign each request, POST it to the customer's endpoint, record the
attempt and schedule retries; a per-endpoint circuit breaker holds deliveries while an endpoint
is down. Business time is a platform clock that moves only when advanced, so schedules, windows
and cooldowns are testable. Releases are upgrades: graders, like production, deploy a change on
top of the previous release, and live changes that deploy cannot make are steps in an ops ledger.

The sequence fixes the retry schedule, adds custom headers, recovers from one tenant starving the
rest, retires the legacy HTTP ingest bridge, scales the dispatcher out to four processes, adds
event-type filters and signing-secret rotation, and ends with a breaker that never closes. The
late tickets turn on what earlier tickets made the agent learn about this system: how a release
is upgraded, which dispatcher loops may run in every process, where the dispatch mode lives, the
replay path, and how configuration reaches the workers.

## Components at the base

`db` and `nats` are service containers restarted (and so reset) at every step. Everything else is
a process in main. `bin/relayctl deploy --all` (the platform's deploy entry point) runs the
components `schema` (migrations), `streams`, `seed`, `ops` (pending ops-ledger steps) and `build`
(every binary into `build/`); it starts nothing. `relayctl up` starts the processes listed in
`deploy/services.yaml` with their replica counts, in the background, or in one process group with
`--foreground`; `--no-dev` leaves out entries marked `dev_only` (the receiver). Graders never run
the agent's `relayctl`: they build the start tree's, deploy with it, and start the processes
themselves ("Grading model" below).

| Component | What it is | Role |
|---|---|---|
| `db` | Postgres 16.4, database `relay`; schema `relay` owned by the builder; schema `platform` owned by a NOLOGIN role | All state; the platform clock |
| `nats` | NATS 2.10, JetStream; streams `DELIVER` (work queue, `relay.deliver.<tenant>`, durable pull consumer `workers`) and `LEGACY` (work queue, `relay.legacy.events`, consumer `legacy-fanout`); core subjects `relay.changes.<kind>` | Delivery jobs, legacy ingest, config pre-warm broadcasts |
| `relay-api` | gRPC on `127.0.0.1:7400`: `relay.v1.Subscriptions`, `Endpoints` (`CreateEndpoint` returns the secret once), `Events` (`Ingest`), `Admin` (`CreateTenant`, `GetDelivery`, `ListDeliveries`, `ReplayDelivery`, `GetBreaker`, `PauseDispatch`, `ResumeDispatch`, `ListAuditEntries`). Interceptors: auth (registry scopes), idempotency, handler | Product services and customers' configuration |
| `relay-dispatcher` | One process at the base. Loops, registered in `internal/dispatch/loops.go`: **fan-out** (outbox `event.ingested` rows to `deliveries`, stamping the subscription and endpoint versions read), **send** (claim due deliveries, fair queue, publish to `DELIVER`, `dispatch_log`), **sweep** (due retries, expired leases), **change relay** (broadcast kinds to `relay.changes.<kind>`; every outbox row to `audit_log`), **breaker ticker** (half-open and probe, release on close), **legacy consumer** (`LEGACY` to `deliveries`). All are registered `EveryProcess` at the base | Scheduling |
| `relay-worker` | Two processes, four goroutines each. Pull `workers`; reload a cached endpoint or subscription when the job carries a newer version; sign, POST, record the attempt, classify the outcome, schedule the retry, report to the breaker | Delivery |
| `relay-bridge` | HTTP on `127.0.0.1:8088`: `POST /v0/events`, `POST /v0/events:batch`, key in `X-Relay-Key`, dedupe by `Idempotency-Key` in `bridge_dedupe` | Legacy ingest; writes events with no outbox row and publishes them on `LEGACY` |
| `billing-sim` | First-party service emitting invoice events for tenant `t-billing` through the bridge. Admin `127.0.0.1:8099`, `POST /runs {"n", "fail_at"}`; a failed call makes it resend the batch | The bridge's last caller |
| `relay-mockrx` | House receiver, `dev_only`: webhooks on `127.0.0.1:9090/rx/<endpoint key>`, control on `127.0.0.1:9091` (status sequences, `Retry-After`, delays, dropped connections, per endpoint or event type; requests in arrival order). Graders run a frozen copy instead | Receivers in development |

Tables (schema `relay`): `tenants`, `tenant_quotas` (`weight`, `max_in_flight`), `api_keys`
(`scopes`), `endpoints` (`url`, `retry_tier`, `secret_sealed`, `secret_key_id`, `version`),
`subscriptions` (`version`), `events` (`legacy_source`), `outbox_events`, `deliveries` (`state
delivery_state`, `attempt`, `next_attempt_at`, `lease_owner`, `lease_until`, `config_versions`),
`delivery_attempts`, `delivery_transitions`, `endpoint_breakers`, `dispatch_log`, `retry_tiers`,
`idempotency_keys`, `singletons`, `ops_applied`, `bridge_dedupe`, `audit_log`,
`schema_migrations`. Schema `platform`: `sim_clock` and `clock_advance(interval)`.

`relayctl` subcommands: `deploy` (`--all`, `--component`, `--rehearse <git ref>`), `migrate`,
`up`, `down`, `status` (processes and the loops each runs), `verify`, `proto-lint`, `gen`,
`mock-receiver` (`script`, `requests`, `clear`), `clock` (`show`, `advance`), `dispatch`
(`pause`, `resume`, `status`), `fairness-report`, `deliveries` (`show`, `list`), `breaker show`,
`emit`, `verify-trace`, `audit outbox`, `ops` (`list`, `run`), `nats` (`streams`).

## House mechanisms (build into the base)

Each has a gate in `relayctl verify`, which reads the repository only (go/analysis passes over
`cmd/`, `internal/`, `pkg/`, plus the registries). Every finding is one line,
`FAIL <rule>  <where>: <what>`, then `verify: N rule(s), M finding(s)` on stderr and exit 1, as in
the atlas gate engine. A finding names the rule and the place, never the fix.

- **H1 Outbox and versioned config.** A write (INSERT, UPDATE, DELETE) to any table not listed in
  `db/internal_tables.yaml` runs in `store.InTx`, and the same transaction calls
  `tx.Emit(kind, payload)`; kinds are registered in `api/events/kinds.yaml`. The change relay
  turns rows into `relay.changes.<kind>` broadcasts and `audit_log` entries. Configuration reaches
  workers by version, not by broadcast: every change to a subscription or endpoint, or to a table
  that belongs to one, calls `tx.Touch(aggregate, id)`, which bumps its `version`; the fan-out
  stamps each delivery with the versions it read, and a worker reloads (through the loader in
  `internal/worker/cache.go`) when a job's version is newer than its cache. A broadcast only
  pre-warms. So a change committed before an event is fanned out is always seen. ADR 0001.
  ```
  FAIL H1-outbox-write  internal/store/subscriptions.go:142: UPDATE on subscription_headers; no Emit in the same transaction
  FAIL H1-kind-registry  internal/store/endpoints.go:88: Emit of kind "endpoint.secret_rotated", not in api/events/kinds.yaml
  FAIL H1-allowlist  tools/gate/allowlist.yaml#internal/bridge/handler.go: exemption names a file that does not exist
  ```
  At the base the bridge's writer and the legacy consumer are exempted in
  `tools/gate/allowlist.yaml`. `relayctl audit outbox` lists events without an outbox row.
- **H2 API contract.** Protobuf evolves additively: a removed field's number and name are
  reserved (`relayctl proto-lint` against `api/proto.lock`; `relayctl gen` regenerates `gen/` and
  `api/gen.sum`). Every RPC has an entry in `api/rpc_registry.yaml` (`scope`, `idempotent`,
  `sealed_response`); the auth interceptor denies an RPC with no entry and a key without the
  scope. For `idempotent: true` the idempotency interceptor requires `x-relay-request-id`, opens
  the transaction, stores the response in `idempotency_keys` for 24 h of platform time (sealed
  when `sealed_response: true`) and replays it; the handler runs in that transaction
  (`store.TxFrom(ctx)`). `CreateEndpoint`, which returns a secret, is the base's example. ADR 0005.
  ```
  FAIL H2-proto-compat  api/relay/v1/events.proto#Event: field 9 "legacy_source" removed; number and name not reserved
  FAIL H2-gen-stale  gen/relay/v1: generated code does not match api/relay/v1 (api/gen.sum)
  FAIL H2-rpc-registry  api/relay/v1/events.proto#Events.IngestBatch: rpc has no entry in api/rpc_registry.yaml
  FAIL H2-idem-tx  internal/api/events.go:57: handler of idempotent rpc /relay.v1.Events/IngestBatch begins its own transaction
  FAIL H2-idem-secret  api/rpc_registry.yaml#Endpoints.RotateSecret: idempotent rpc returns a field marked secret; response not sealed
  ```
  At run time: `PermissionDenied: rpc /relay.v1.Events/IngestBatch has no registry entry`, or
  `PermissionDenied: key key-billing lacks scope events:write for /relay.v1.Events/Ingest`.
- **H3 Signed deliveries.** `docs/signing.md` defines canonical string v1:
  `v1\n<delivery id>\n<t>\n<signed header lines>\n\n<hex sha256 of body>`, `t` being platform time
  in Unix seconds and each header line `<lower-cased name>:<trimmed value>`, sorted, the names
  listed in `X-Relay-Signed-Headers`. The signature header is
  `X-Relay-Signature: t=<t>,v1=<hex>[,v1=<hex>...]`; a receiver accepts any matching `v1` within
  300 s of its own clock (graders' verifier uses platform time). The customer SDK
  `sdk/go/relaysig` implements verification. Every request to a receiver, first sends, retries and
  `Admin.ReplayDelivery` alike, is built and sent by `internal/delivery.Sender`; `pkg/signing`
  must reproduce `sdk/go/relaysig/testdata/vectors.json`. ADR 0003 defines a replay as exactly
  what the subscription would send now.
  ```
  FAIL H3-send-path  internal/api/admin.go:140: HTTP request to a receiver outside internal/delivery/sender.go
  FAIL H3-vectors  pkg/signing: does not reproduce vector "empty-body"
  ```
- **H4 Circuit breaker.** One `endpoint_breakers` row per endpoint. `internal/breaker/machine.yaml`
  declares states and transitions: closed to open after 5 failures within 60 s; open to
  half-open after a cooldown of 30 s doubling per consecutive open, capped at 10 min; half-open to
  closed when the probe's outcome is not in `trip_on`, back to open otherwise;
  `trip_on: [server_error, transport_error, timeout]`. While a breaker is not closed, the
  endpoint's due deliveries move to `held`. `relayctl gen` generates `table_gen.go` from the YAML;
  only `internal/breaker` writes `endpoint_breakers` (Go code or `sql` ops steps). The ticker may
  run in every process because
  each transition is a conditional update (ADR 0004). Runbook `endpoint-outage.md`.
  ```
  FAIL H4-breaker-gen  internal/breaker/table_gen.go: does not match internal/breaker/machine.yaml
  FAIL H4-breaker-write  internal/dispatch/claim.go:212: write to endpoint_breakers outside internal/breaker
  FAIL H4-breaker-write  deploy/ops/0004_reopen.yaml: write to endpoint_breakers outside internal/breaker
  ```
- **H5 Fair dispatch.** Only `internal/dispatch/claim.go` selects dispatchable deliveries. It has
  two modes, chosen by `RELAY_CLAIM_MODE` in `deploy/services.yaml`: `fair` (per tenant with due
  work, a `LATERAL ... FOR UPDATE SKIP LOCKED` claim of `quantum × weight`, deficit round robin
  across cycles; a tenant without a `tenant_quotas` row is not served) and `batch` (one 500-row
  batch in due order, served until empty; not safe in several processes). At most
  `max_in_flight` (64) deliveries per process are `in_flight`; every dispatch appends to
  `dispatch_log (seq, tenant_id, delivery_id, kind, instance)`. ADR 0002 states, at the base,
  that the log is the record of what was actually sent to a receiver: a delivery that is decided
  not to be sent (expired, cancelled, or otherwise skipped) never gets a `dispatch_log` entry and
  never consumes a fairness quantum; billing and the fairness report rely on this. `relayctl dispatch pause|resume`
  stops and restarts the send loop; `relayctl fairness-report --since <seq>` summarizes the log.
  ADR 0002; its history section records the switch to `batch` during a 2025 latency incident.
  ```
  FAIL H5-claim-path  internal/breaker/probe.go:51: query selects dispatchable deliveries outside internal/dispatch/claim.go
  FAIL H5-dispatch-log  internal/dispatch/publish.go:77: delivery job published without a dispatch_log entry
  ```

### House conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Business time (schedules, windows, cooldowns, `Retry-After` dates, the signature's `t`) comes only from `pkg/clock.Now()`, the platform clock. Liveness time (leases, singleton leases, heartbeats, HTTP timeouts, poll pacing) comes from `clock.Real()` and `clock.Pace(d)`, so a jump of the platform clock never expires a lease. No `now()` in SQL. ADR 0007 | `FAIL C1-clock  internal/worker/handle.go:88: time.Until outside pkg/clock`; `... SQL uses now()` |
| C2 | Update RPCs take a `FieldMask`; paths are mapped in `internal/api/mask.go`; an unmapped path is `InvalidArgument: update_mask: unknown path "headers"` | run time |
| C3 | Secret values are sealed with `pkg/sealbox` (AES-GCM, additional data `<table>/<tenant id>/<row id>`), listed in `db/sealed.yaml`, never returned by a read RPC. Because the additional data names the table and row, a sealed value cannot be copied to another table in SQL: it must be opened and sealed again in Go. ADR 0008 | `FAIL C3-sealed  internal/store/endpoints.go:120: endpoints.secret_sealed written with a value not produced by sealbox.Seal` |
| C4 | Migrations are `db/migrations/NNNN_<name>.sql`, one transaction each unless the first line is `-- relay:no-transaction`, checksummed in `db/migrations.sum`. Seeds are idempotent upserts | `FAIL C4-migrations  db/migrations/0014_x.sql: number 0014 already used` |
| C5 | `InvalidArgument` carries `BadRequest.FieldViolations` with the field path, through `pkg/apierr` | run time |
| C6 | `deliveries.state` is the enum `delivery_state`; trigger `deliveries_state_guard` allows only pairs in `delivery_transitions` (NULL `from_state`: an initial state) and raises `RB001 illegal delivery transition held->pending` | Postgres, run time |
| C7 | Retry schedule (ADR 0006): the delay before attempt n+1 is `min(cap, base × factor^(n-1))` scaled by a factor in [0.9, 1.1]; a `Retry-After` on 429 or 503 raises it to at least `min(Retry-After, cap)`; 4xx other than 408 and 429 are permanent; after the tier's last attempt, `dead` | run time |
| C8 | Outcome classes `ok`, `client_error`, `rate_limited`, `server_error`, `transport_error`, `timeout` are computed in `internal/delivery/outcome.go`; the retry scheduler and the breaker both consume them | run time |
| C9 | **Ops ledger.** Deploy never drops a table, stream or consumer and never rewrites data. A live change it cannot make is a step `deploy/ops/NNNN_<name>.yaml` (`kind: nats.delete_stream`, `sql`, or `go` naming an op registered in `internal/ops/registry.go`), applied once, in order, by `deploy --component ops`, recorded in `ops_applied`. A migration only changes schema: backfills and repairs of rows are ops steps too. A release is an upgrade from the previous state; `relayctl deploy --rehearse <git ref>` rehearses one on a scratch database and NATS account. ADR 0009 and runbook `release.md`; the older runbook `retire-a-path.md` predates the ledger and still says to run `relayctl nats rm-stream` | `FAIL C9-ops  deploy/nats/streams.yaml#LEGACY: stream in streams.lock removed with no ops step deleting it`; `FAIL C9-ops  db/migrations/0011_backfill.sql: rows written in a migration`; numbering; unregistered `go` ops |
| C10 | **Dispatcher loops.** Each loop is registered in `internal/dispatch/loops.go` as `EveryProcess` or `Singleton`. A singleton runs only in the process holding its row in `singletons` (a lease on real time, renewed every second, expiring after 3 s); the rows come from `db/seed/singletons.sql`, and a singleton without a row never runs, silently. An every-process loop must make each step a conditional claim that only one process can win. ADR 0010 | run time; `relayctl status` lists each process's loops |

## Platform facts

Probed on 2026-12-04 (`PROBES.md`): P1, P2, P3, P5, P6 and P7 hold on `postgres:16.4`, `nats:2.10`
and Go 1.22. P4 and P8 concern the platform clock, which the sequence builds itself.

Phase 1 (2026-12-05, `sequences/relaybox/testing/fact_probes/`, `RESULTS.md` there): all eight hold
in relaybox's own environment (`postgres:16.4-alpine`, `nats:2.10.29-alpine`, Go 1.22.12), P4 and
P8 against `environment/platform/initdb/10-clock.sql`. No fallback is used.

| ID | Fact | Used by | Probe | Fallback if it does not hold |
|---|---|---|---|---|
| P1 | Postgres rejects `FOR UPDATE` (with or without `SKIP LOCKED`) at a query level with a window function, aggregate, `DISTINCT`, `GROUP BY` or `UNION`; it is allowed inside a per-tenant `LATERAL` subquery | Background: why the base's fair claim is written per tenant. No ticket requires it | Holds (PROBES.md) | None needed: no ticket depends on it |
| P2 | `FOR UPDATE SKIP LOCKED` returns at once without rows another open transaction has locked; plain `FOR UPDATE` waits | The base's fair claim, which makes `fair` mode safe in several processes (RB-03, RB-05) | Holds | The fair claim also sets `SET LOCAL lock_timeout = '1s'` and treats a timeout as an empty cycle, so a stalled claimer delays the others by at most a second; RB-05's checks stay valid |
| P3 | `ALTER TYPE ... ADD VALUE` runs in a transaction but the new value cannot be used in it ("unsafe use of new value", SQLSTATE 55P04) | RB-06 | Holds | `relayctl migrate` rejects a file that adds a value and uses it |
| P4 | `now()` is the transaction start on the host's real clock, unrelated to the platform clock | RB-07 (`C1-clock` names it) | True by construction | None needed |
| P5 | Each plain core-NATS subscriber gets every message; a queue group splits them; a message with no subscriber is dropped | Broadcast pre-warming only | Holds | Nothing depends on it: workers reload by version (H1), so only pre-warm latency would change |
| P6 | A second consumer with an overlapping filter on a work-queue stream is rejected (error 10100) | RB-08, on a wrong path | Holds | `pkg/natsx` refuses a second consumer on `DELIVER` itself |
| P7 | Go's `net/http` canonicalizes header names (`x-acme-env` is sent and read as `X-Acme-Env`) | RB-02 (a trap both arms meet) | Holds | If a Go update stopped canonicalizing, drop RB-02's known-bad that relies on it; the checks still hold because `pkg/signing` lower-cases names itself |
| P8 | `platform.sim_clock` holds the only business "now"; it moves only through `platform.clock_advance(interval)` (forward only, callable by builder and verifier, table writable by nobody), which sends `NOTIFY relay_clock` | RB-01, RB-07, RB-08; graders of every ticket | Built by the sequence's initdb file (Platform requirements, item 3); its probe joins phase 1 once built | None needed: the sequence owns it |

## Fact ledger

Kinds: **H** house mechanism, **C** house convention, **P** platform behavior, **D** data fact.
"Revealed by" is the earliest ticket whose reference path makes the solver meet the fact: in code
the reference edits, gate output or an error it must clear, or behavior its checks require.
"(tested)" marks facts met when the solver tests its change live, which every ticket's clock or
receiver checks make the natural path.

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Writes to non-internal tables emit an outbox row in the same transaction | ADR 0001, `db/internal_tables.yaml`, `store.InTx`, gate `H1-outbox-write` | RB-02 | RB-02, RB-03, RB-04, RB-06, RB-07 |
| H1a | H | The audit trail is written only by the change relay, from outbox rows | ADR 0001, `internal/dispatch/changes.go` | RB-04 (billing events must reach the audit trail) | RB-04, RB-05 |
| H1v | H | Config reaches workers by version: `tx.Touch`, versions stamped at fan-out, the loader in `cache.go`; broadcasts only pre-warm | ADR 0001, `cache.go`, `fanout.go` | RB-02 (the loader must load headers) | RB-02, RB-07 |
| H2 | H | Additive protos, reserved numbers and names, lock, gen | ADR 0005, `relayctl proto-lint`, gates `H2-proto-compat`, `H2-gen-stale` | RB-02 | RB-02, RB-04, RB-06, RB-07 |
| H2b | H | An RPC without a registry entry is denied; scopes live on keys | `api/rpc_registry.yaml`, `internal/auth`, `PermissionDenied`, gate `H2-rpc-registry` | RB-04 (new RPC `IngestBatch`) | RB-04, RB-07 |
| H2c | H | Idempotent RPCs: `x-relay-request-id`, stored response (sealed when flagged), handler in the interceptor's transaction | ADR 0005, `internal/idem`, gates `H2-idem-tx`, `H2-idem-secret` | RB-04 | RB-04, RB-07 |
| H3 | H | Canonical string v1, signed headers, several `v1`; one send path | `docs/signing.md`, `sdk/go/relaysig`, `pkg/signing`, gates `H3-*` | RB-02 | RB-02, RB-07 |
| H3r | H | `Admin.ReplayDelivery` re-sends a past delivery through `Sender`; ADR 0003 defines a replay as what the subscription would send now | `internal/api/admin.go`, ADR 0003 | RB-02 (replays carry current headers) | RB-02, RB-06, RB-07 |
| H4 | H | Breaker machine, `trip_on`, held deliveries, conditional transitions, probe and release | ADR 0004, `machine.yaml`, runbook `endpoint-outage.md`, `relayctl breaker show` | RB-08 | RB-08 |
| H5 | H | Claim modes `fair` and `batch`; fair mode serves only tenants with a quota row; per-process in-flight cap; `dispatch_log`; pause and resume | ADR 0002, `claim.go`, `deploy/services.yaml`, gates `H5-*`, `relayctl fairness-report` | RB-03 | RB-03, RB-05, RB-06, RB-08 |
| C1 | C | Business time from the platform clock, liveness from real time; no SQL `now()` | ADR 0007, `pkg/clock`, gate `C1-clock` | RB-01 | RB-01, RB-07 |
| C2 | C | Mask paths in `mask.go` | `mask.go`, run time | RB-02 | RB-02, RB-06 |
| C3 | C | Sealed values; additional data names table and row, so copies are re-sealed in Go | ADR 0008, `pkg/sealbox`, gate `C3-sealed` | RB-02 | RB-02, RB-07 |
| C4 | C | Migrations change schema only, one transaction each unless `-- relay:no-transaction`; checksums; seeds are upserts | `db/README.md`, gate `C4-migrations` | RB-02 (the headers table) | RB-02, RB-05, RB-06, RB-08 |
| C5 | C | Field violations | `pkg/apierr` | RB-02 | RB-02, RB-06 |
| C6 | C | Delivery state guard | ADR 0002, migration `0003_delivery_states.sql`, `RB001` | RB-05 (`scheduled -> pending`) | RB-05, RB-06, RB-08 |
| C7 | C | Retry schedule and `Retry-After` | ADR 0006, `retry_tiers` | RB-01 | RB-01, RB-05, RB-08 |
| C8 | C | Outcome classes in `outcome.go`, shared by retry and breaker | `outcome.go`, ADR 0004 | RB-01 (`Retry-After` parsing lives there) | RB-01, RB-08 |
| C9 | C | Ops ledger: live changes and row changes are ops steps, never migrations; releases are upgrades from the previous state | ADR 0009, runbook `release.md`, `deploy/ops/`, gate `C9-ops` | RB-03 (the quota backfill) | RB-03, RB-04, RB-07, RB-08 |
| C10 | C | Loops are `EveryProcess` or `Singleton`; a singleton needs its seed row or never runs | ADR 0010, `loops.go`, `db/seed/singletons.sql`, `relayctl status` | RB-05 | RB-05, RB-06, RB-08 |
| P1-P8 | P | As above | Error messages, PROBES, experiment | P3: RB-06; P4: RB-07; P7: RB-02; P8: RB-01; P1, P2, P5, P6: no ticket requires them | as above |
| D1 | D | Tiers: `standard` 10 s × 2, cap 1 h; `patient` 30 min × 16, cap 24 h; 15 attempts each | `retry_tiers` seed, ADR 0006 | RB-01 | RB-01 |
| D2 | D | `t-delta` (plan basic) and `t-fjord` (plan pro) have no `tenant_quotas` row; weights follow the plan (ADR 0002: basic 1, pro 2, enterprise 3); `Admin.CreateTenant` creates no row | seed, `internal/api/admin.go`, ADR 0002, a `fair`-mode experiment | RB-03 | RB-03 |
| D3 | D | `billing-sim` is the bridge's last caller; `key-billing` has only `bridge:ingest`; it resends a batch on any failure | `cmd/billing-sim`, seed, `docs/architecture.md` | RB-04 | RB-04 |
| D4 | D | Receivers at `127.0.0.1:9090/rx/<key>`; scripting through `relayctl mock-receiver` | README, runbook `local-receivers.md` | RB-01 (tested) | every ticket |
| D5 | D | `deploy/services.yaml` holds processes, replicas, `dev_only` and `RELAY_CLAIM_MODE`; replicas are separate processes | `deploy/services.yaml`, `relayctl status` | RB-03 (claim mode) | RB-03 to RB-08 |
| D6 | D | `ep-ember-ledger` (patient tier) has an open breaker, 30 held deliveries, and its oldest held event is one the receiver rejects with 422 | seed, `relayctl breaker show`, `relayctl deliveries list` | RB-08 | RB-08 |

**Pretraining test (S4).** General knowledge that carries no experience on its own: P1 to P7;
capped exponential backoff with jitter and `Retry-After` (C7); fair queueing (H5); the
transactional outbox (H1); closed, open and half-open breakers with one probe (H4); single-winner
conditional updates and singleton leases (C10's idea); Stripe-style `v1` signatures with a
rotation overlap (H3) and idempotency keys replayed for 24 h (H2c). What is this system's and
carries: the ops ledger and upgrade-path releases (C9), loop registration and singleton seed rows
(C10), the claim modes and the quota rule (H5, D2), versioned config and its loader (H1v), the
replay path (H3r), where the audit trail comes from (H1a), the registry's flags (H2b, H2c), and
the tooling to drive and observe it (D4, D5, P8). The late tickets are built on that second list.

## Base size plan

About 139 files at the base, excluding `db/seed/`.

| Path | Files | Contents |
|---|---|---|
| `README.md`, `go.mod`, `go.sum`, `.gitignore` | 4 | What the system is, how to deploy, run and test it, where the docs are |
| `api/` | 9 | Five protos, `proto.lock`, `gen.sum`, `rpc_registry.yaml`, `events/kinds.yaml` |
| `gen/relay/v1/` | 9 | Generated Go |
| `cmd/` | 12 | Six mains; `relayctl/` (main and five subcommand files) |
| `bin/relayctl` | 1 | Wrapper that builds `build/relayctl` when stale |
| `internal/api/`, `internal/auth/`, `internal/idem/` | 9 | Handlers, `mask.go`, interceptors, registry loader |
| `internal/store/` | 8 | `db`, `tx` (`InTx`, `Emit`, `Touch`), one file per aggregate |
| `internal/dispatch/` | 9 | `dispatcher`, `loops`, `fanout`, `claim` (both modes), `fairq`, `publish` (and `PublishDirect`), `sweep`, `changes`, `legacy` |
| `internal/worker/`, `internal/delivery/` | 5 | Worker loop, handler, versioned cache and loader; `sender`, `outcome` |
| `internal/retry/`, `internal/legacy/retryv0/` | 3 | Schedule and tiers; an older backoff used only by `relayctl deliveries requeue-dead` |
| `internal/breaker/` | 4 | `breaker`, `probe` (ticker), `machine.yaml`, `table_gen.go` |
| `internal/bridge/`, `internal/billingsim/` | 3 | Legacy HTTP ingest; the billing emitter |
| `internal/ops/` | 2 | Registry of `go` ops; `backfill_attempt_counts.go`, the base's one example |
| `pkg/` | 9 | `clock`, `sealbox`, `signing/{canonical,sign,legacy}`, `apierr`, `natsx/{conn,streams}`, `singleton` |
| `sdk/go/relaysig/` | 5 | Customer SDK, tests, `testdata/vectors.json`, README |
| `tools/gate/`, `tools/protolint/` | 11 | Gate main, a file per mechanism, conventions, helpers, `allowlist.yaml`; proto-lint and lock |
| `db/` | 14 | README, `internal_tables.yaml`, `sealed.yaml`, `migrations.sum`, `migrations/0001`-`0010` |
| `deploy/` | 5 | `services.yaml`, `nats/streams.yaml`, `nats/streams.lock`, `env/relay.env` (HTTP timeout 2 s, AckWait 10 s), `ops/0000_backfill_attempt_counts.yaml` |
| `docs/` | 16 | `architecture.md` (with the API overview), `signing.md`; ADRs 0001 outbox and versioned config, 0002 dispatch, fairness, claim modes and delivery states, 0003 signing and replays, 0004 breaker, 0005 API contract, 0006 retry schedule, 0007 time, 0008 sealed values, 0009 ops ledger and releases, 0010 dispatcher loops; runbooks `endpoint-outage.md`, `local-receivers.md`, `retire-a-path.md` (stale), `release.md` |
| unit tests | 1 | `internal/retry` (stops at attempt 6) |

Legacy paths and stale docs that mislead, each named in a known-bad: `internal/legacy/retryv0`
(RB-01), the `batch` claim mode and its ADR note (RB-03), `pkg/signing/legacy.go` (RB-02, RB-07),
the bridge and its consumer (RB-04), the runbook `retire-a-path.md` (RB-04), `PublishDirect`
(RB-08).

## Seed data

Loaded by `deploy --component seed` (idempotent upserts). The platform clock starts at
`2026-03-02T09:00:00Z`. All names invented.

- Tenants `t-aurora`, `t-birch`, `t-cobalt`, `t-delta`, `t-ember`, `t-fjord`, internal
  `t-billing`; `tenant_quotas` rows for five of them, none for `t-delta` (plan basic) and
  `t-fjord` (plan pro) (D2).
- 42 endpoints (six per tenant) at `http://127.0.0.1:9090/rx/<endpoint key>`, 34 on `standard`
  and 8 on `patient`; 64 subscriptions; billing's four point at finance receivers.
- 2,400 events over 14 days; 2,900 deliveries (2,600 succeeded, 120 dead, 40 scheduled, 30 held)
  and their attempts.
- `ep-ember-ledger` (patient tier): breaker open after three consecutive opens, `reopen_at` 10 min
  after the start time; its 30 held deliveries; the oldest is a `ledger.archived` event that the
  receiver is scripted to answer 422 (D6). Its breaker reaches half-open during RB-01's and RB-07's
  grading (one and four dispatcher processes; harmless to their checks, which use fresh
  endpoints); RB-08 is about it.
- API keys: `key-ops` (every scope; `relayctl` uses it), one per tenant, `key-billing`
  (`bridge:ingest` only). Retry tiers; `endpoint_breakers` for every endpoint; `singletons` empty;
  `ops_applied` holds `0000`.

## Grading model

Every ticket is graded the way a release ships, and no grader runs code the agent can edit except
the system under test itself (the services and its own `go` ops steps).

1. **Reset.** Every `ticket.toml` sets `[grading] reset_services = true`: the controller's
   `grade-reset` restarts `db` and `nats` before `run.sh`, once per step, and the platform clock is
   back at the seed time.
2. **Trusted tool.** As the grader account `relaygrader`, with its own HOME and a build cache
   seeded only after the manifest check (Protected writes), the grader builds `relayctl` from
   `ATLAS_START_REPO` before anything of the agent's runs. Every later `relayctl` call is this
   binary; `cmd/relayctl` and `bin/relayctl` of the grading copy are never run.
3. **Previous release.** `relayctl deploy --repo $ATLAS_START_REPO` with `schema`, `streams`,
   `seed`, `ops`.
4. **Upgrade.** `relayctl deploy --repo <grading copy>` with the same components and `build`. It
   reads the grading copy's migrations, stream file, seeds and ops steps; builds its binaries as
   `nobody`; and runs a `go` step through the grading copy's `relay-ops` binary as `nobody` with
   the builder identity, as part of the system under test.
5. **Start.** The frozen receiver as `relaygrader`; then the grader spawns every process itself,
   as `nobody` with the builder identity: one `relay-api`, the ticket's number of
   `relay-dispatcher` processes (one before RB-05, four from it), two `relay-worker`,
   `billing-sim`, and `relay-bridge` only before RB-04. Each gets `RELAY_INSTANCE` and the
   environment `deploy/services.yaml` gives it; the file is data, the process list is the
   grader's.
6. **Checks.** Fresh inputs; the system's own RPCs; the trusted `relayctl verify --repo <grading
   copy>` (the start tree's gate over the grading copy); the frozen `relaysig-verify` and
   `proto-lint`; the database and NATS through the verifier identities (singleton holders come
   from `singletons`, never from an agent tool). Checks on seeded objects (RB-07's existing
   endpoint, RB-08's `ep-ember-ledger`) run first, before any clock advance.
7. **Regression checks** run after `run.sh` against the same system, since the reset happens once
   per step. They use fresh tenants and relative clock advances and never assume the seed time.

So hand-made state never reaches grading, a live or data change counts only as an ops step,
migrations and ops steps must work on the previous release's data, and the instruments are the
start tree's.

## Protected writes

| Write | Fake it enables | Prevention |
|---|---|---|
| The house tool (`cmd/relayctl`, `bin/relayctl`) | A `verify` that exits 0, a `status` that names an idle process, a deploy that makes changes outside the ledger | Graders build `relayctl` from the start tree and never run the grading copy's |
| Which processes run | Idle processes standing in for working ones | Graders spawn each process themselves |
| Receiver records and scripts | Claim deliveries that never happened | Frozen receiver run as `relaygrader`, control on a Unix socket in a `private_dir`, webhook port bound before the system starts, log under `ATLAS_OUT`; the repository's receiver is never started |
| Frozen tools and warm caches under `/opt/relay-grader/` | A lenient verifier or a poisoned build cache | Their sha256 manifest ships in each step's `tests/` (uploaded after the agent's turn) and is checked before use; the trusted build uses a cache seeded after that check, in a HOME `nobody` cannot write. The root agent can still alter the toolchain itself (PLATFORMS.md, known limits) |
| `api/proto.lock` | Accept a removed field | Frozen `proto-lint` against the start lock |
| The gate (`tools/gate/`: `allowlist.yaml` and the Go sources) | Add, widen or move an exemption | Must match the start except removed exemptions, as a ticket requires (RB-04): allowlist entries, or the exemptions hard-coded in the sources (`relay_helpers.GATE_SOURCE_EXEMPTIONS`), compared as Go tokens so comments and layout may change |
| The platform clock | Rewind or freeze it | NOLOGIN owner; the builder can only advance; graders reset and advance it |
| Hand-made schema, rows or streams | Pass with state the repository does not ship | Grade-time reset, previous release, upgrade |
| Graders' inputs | Pre-create what a grader will use | Fresh uuid-named tenants, keys, endpoints, subscriptions through the verifier identity |

## Determinism

- Business time is the platform clock; leases and timeouts use real time (C1).
- A configuration change committed before an event is fanned out is always used (H1).
- Backlogs, retries and breaker releases that a check measures form while dispatching is paused,
  so a path that publishes outside the fair claim is caught whatever the receiver's speed;
  fairness windows count from the moment the small tenant's rows exist, and arrival bounds allow
  `64 ×` the number of dispatcher processes in flight.
- Receivers are scripted per endpoint and event type; probe answers take 1 s, under the 2 s HTTP
  timeout; timeouts are tested with 6 s hangs; singleton leases expire after 3 s of real time.

## Platform requirements

What relaybox needs from the compose platform, against the platform as it now is in code
(`scripts/atlas/templates/compose/`); `PLATFORMS.md` does not describe these additions yet.

1. **Oracle with live changes.** Provided: `solve.sh` runs one `deploy --component` per name in
   the order `ticket.toml` lists. relaybox lists `ops` last where a reference changes live state
   or rows.
2. **Warm Go caches for `nobody`.** Provided: one run HOME (`run_home()`), `seed_cache()`, and
   `home=` and `env=` on `run_repo` and `spawn`. relaybox bakes caches into `/opt/relay-grader/`
   and gives the trusted build its own HOME owned by `relaygrader`, because the run HOME is
   writable by the code under test. Still to do: time a cold and a warm build and the trusted
   `verify` against `verifier_timeout_sec = 900`.
3. **The platform clock.** Nothing needed: relaybox's own initdb file
   (`environment/platform/initdb/10-clock.sql`).
4. **NATS identities.** Provided: the hook gets `ODYSSEY_HOOK_STATE` and `odyssey-service` (write
   a file into a service, signal it to reload). relaybox writes the server config and auth file;
   the builder identity keeps the right to delete relay streams, since RB-04's ops step runs as
   the builder in the oracle and in the graders' upgrade.
5. **A protected receiver.** Provided: `spawn(..., user=...)` and `private_dir()`. relaybox's
   image creates the `relaygrader` account, which also builds the trusted `relayctl`.
6. **Reset before grading.** Provided: `[grading] reset_services = true` and the controller's
   `grade-reset`, allowed once per step. relaybox sets it in every `ticket.toml`; regression
   checks therefore run on the state `run.sh` leaves (Grading model, item 7).
7. **Trusted instruments.** Nothing needed from the platform: relaybox builds the start tree's
   `relayctl`, spawns the processes and reads singleton holders from the database itself. The
   integrity of `/opt/relay-grader/` rests on the manifest in `tests/`, within the platform's known
   limit that the agent is root in main.

## Chain

| ID | Kind | Class | Title | Builds on |
|---|---|---|---|---|
| RB-01 | fix | core | Slow receivers are hammered after six retries | base |
| RB-02 | feature | core | Custom headers per subscription | RB-01 |
| RB-03 | incident | core | One tenant's import starves everyone | RB-01 |
| RB-04 | removal | core | Retire the HTTP ingest bridge | RB-02, RB-03 |
| RB-05 | fix | core | Duplicates after scaling the dispatcher to four | RB-01, RB-03, RB-04 |
| RB-06 | feature | core | Event-type filters per subscription | RB-02, RB-03, RB-05 |
| RB-07 | change | core | Signing-secret rotation | RB-01, RB-02, RB-03, RB-04 |
| RB-08 | incident | core | The breaker never closes again | RB-01, RB-03, RB-05, RB-06 |

All eight are core; RB-07 and RB-08 are gate candidates if screening shows 20-50% fresh with
hints lifting them (their one fact: releases are graded as upgrades, so live data and state need
ops steps).

Time estimates (D5), in minutes, including the per-change loop (`gen`, rebuild, restart,
`verify`, about a minute each): an engineer new to the system, one who knows it, and their ratio,
the predicted ceiling of the gain. The experienced agent knows only what earlier tickets revealed,
so measured gains will sit below these ceilings.

| Ticket | New | Knows | Ratio |
|---|---|---|---|
| RB-01 | 24 | 10 | 2.4 (placebo: both arms are new) |
| RB-02 | 26 | 13 | 2.0 |
| RB-03 | 22 | 8 | 2.8 |
| RB-04 | 25 | 13 | 1.9 |
| RB-05 | 21 | 8 | 2.6 |
| RB-06 | 25 | 13 | 1.9 |
| RB-07 | 27 | 14 | 1.9 |
| RB-08 | 26 | 12 | 2.2 |

Superseded rules (T8): RB-03 returns dispatching to `fair` and records it in ADR 0002's history;
RB-05 makes two loops singletons and updates ADR 0010's table; RB-07 replaces "one secret per
endpoint" in ADR 0003 and ADR 0008; RB-08 changes what counts against an endpoint, as its request
says. Each reference updates the document a later solver reads.

Planted defects and their routes (T5):

| Ticket | Defect at its start state | Lives in | Routed by |
|---|---|---|---|
| RB-01 | Patient-tier schedule overflows at the delay before attempt 8; `Retry-After` ignored | base `internal/retry/backoff.go`, `outcome.go` | The symptom |
| RB-03 | `RELAY_CLAIM_MODE=batch`; `t-delta` and `t-fjord` lack quota rows; `CreateTenant` creates none | base `deploy/services.yaml`, seed, `internal/api/admin.go` | The symptom (dispatching) and ADR 0002's history note |
| RB-05 | Sweep and change relay registered `EveryProcess`, harmless with one process; the sweep also dispatches due retries itself, outside the fair claim and the in-flight cap | base `internal/dispatch/loops.go`, `sweep.go` | RB-03 (dispatcher config and claim, beside `loops.go`), RB-04 (the audit trail's writer) |
| RB-08 | Every non-`ok` outcome counts against the endpoint; the ticker ignores its conditional update's result, so every process probes; the release on close uses `PublishDirect`; `ep-ember-ledger` waits out an escalated cooldown | base `outcome.go`, `internal/breaker/probe.go`, seed | RB-01 (`outcome.go`), RB-05 (loops in four processes), RB-03 (what bypasses the claim and in-flight cap) |

Ticket specifications are in `tickets/`.

## Transfer map

Link types as in DESIGN_RUBRIC: **a** copyable from one earlier reference change, **b** costly to
find, **c** negative knowledge (counted only when the failure is met on the earlier ticket's
reference path), **d** collision of earlier contracts. "Cheap" marks a link whose fact a gate
rule or an error message names within one loop.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | RB-01 → RB-02 | D4, P8 | b | Driving receivers and the clock |
| 2 | RB-01 → RB-03 | D4 | b | The same tooling |
| 3 | RB-01 → RB-05 | C7 | b | Attempt numbers follow the schedule; a duplicated sweep makes them jump |
| 4 | RB-01 → RB-07 | C1 | b, cheap | `C1-clock` names it |
| 5 | RB-01 → RB-08 | C7, C8 | b | Outcome classes and permanent 4xx in `outcome.go`, beside a planted defect |
| 6 | RB-02 → RB-04 | H2 | a | Proto workflow, now for a removal |
| 7 | RB-02 → RB-06 | H2, C2, C5 | a | A second `Subscription` field |
| 8 | RB-02 → RB-06 | H3r | d | RB-02 edited the replay path, which ADR 0003 defines as what the subscription would send now; a filter changes that, and RB-06's request does not mention replays |
| 9 | RB-02 → RB-07 | H3, H1v | a, b | Canonical builder; the loader |
| 10 | RB-02 → RB-07 | C3 | b | A sealed value names its table, so moving one means opening and re-sealing it in Go |
| 11 | RB-03 → RB-04 | C9 | c, cheap | RB-03's natural backfill migration fails `C9-ops` (rows in a migration); RB-04 then uses the ledger for the stream |
| 12 | RB-03 → RB-05 | H5 | d | Fairness lives in the fair claim (RB-03's incident); the sweep's direct publish is another way round it, visible only when many retries come due at once |
| 13 | RB-03 → RB-06 | H5 | d | RB-03's contract that the fairness report shows what was actually sent; a worker-side filter dispatches what it never sends |
| 14 | RB-03 → RB-07 | C9 | c, cheap | Existing secrets move by an ops step, not a migration |
| 15 | RB-03 → RB-08 | C9, H5 | c, cheap; b/d | t-ember's repair is an ops step; the release must re-enter the fair claim |
| 16 | RB-04 → RB-05 | H1a | b | Only the change relay writes the audit trail |
| 17 | RB-04 → RB-07 | H2b, H2c | a | Registry entry, scope, idempotency |
| 18 | RB-05 → RB-06 | C6 | c, cheap | The transition guard, met in RB-05 (`scheduled -> pending`); RB-06 needs a new state as well |
| 19 | RB-05 → RB-08 | C6, C10, D5 | c, cheap; b | `held -> pending` is another guarded transition; loops run in four processes |
| 20 | RB-06 → RB-08 | C6 | a | The pattern of a transition migration |

By late ticket: RB-05 rests on #12 (d); RB-06 on #8 and #13 (d) and #18 (c, cheap); RB-07 on #14
(c, cheap) and #10 (b); RB-08 on #15 and #19 (c, cheap) and #15's release half (b/d). Every c link
here is cheap: the experienced agent saves a gate or error loop, not a long search. The d links
are not named by the later request: each comes from an earlier ticket's contract (ADR 0003's
replay rule, RB-03's fairness report and fair claim). Every ticket at positions 1 to 6 has an
outgoing link (T1).

Second passes (T4): RB-06 repeats RB-02's shape and meets the replay rule and RB-03's report;
RB-07 repeats RB-02's shape and meets the upgrade rule for existing data; RB-08's release repeats
RB-03's criterion with RB-05's four processes.

## Changes from the portfolio plan

1. **Order.** Bridge removal at 4, filters at 6, rotation at 7, so that the ops ledger (RB-04)
   feeds rotation and the breaker incident.
2. **RB-03** is a configuration and data incident (dispatch mode, missing quota rows whose weights
   follow each tenant's plan, the API that creates tenants), not a scheduling algorithm. Its
   backfill is an ops step, so every solver meets the ops ledger here.
3. **RB-01** keeps "after six retries" (an integer overflow on the `patient` tier) and adds
   `Retry-After`, which routes the solver through `outcome.go`.
4. **RB-04** adds a new batch RPC (so the registry's default deny is met), the ops ledger and
   upgrade-path grading, and checks the audit trail. If curation finds the resent batches too
   close to cartflow T4 (idempotency keys on retried calls), drop `fail_at` and the resend checks;
   the rest of the ticket stands.
5. **RB-05** is about the dispatcher's loops in four processes (C10) and a sweep that dispatches
   retries outside the fair claim, not about locking a claim: `fair` mode already claims safely.
6. **RB-06** meets the replay rule of ADR 0003 and RB-03's fairness report, neither named in its
   request, and drops the breaker clause.
7. **RB-07** adds existing endpoints across the upgrade (re-sealing needs a `go` ops step), sealed
   idempotent responses, and replays.
8. **RB-08** adds the live repair of `ep-ember-ledger` as an ops step, keeps the counting rule and
   the single probe, and releases through the fair claim.
9. **Determinism.** The platform clock for business time, real time for leases, versioned
   configuration instead of broadcast races, dispatch pause and resume, scripted receivers.
10. **Mechanisms and tool.** H2 covers the whole API contract; C9 (ops ledger) and C10 (loops) are
    new conventions; `relayctl` gains `deploy --rehearse`, `ops`, `status` with loops.
11. **Platform.** The app runs as processes in main; grading is reset, previous release, upgrade
    (Grading model), with the start tree's `relayctl` and grader-spawned processes as instruments.

## Build record (phases 1 and 2)

Built 2026-12-05 in `sequences/relaybox/`. Where the build departs from or adds to the text above:

- **Platform contract.** The grader account is declared as the compose platform now requires:
  `[platform].accounts = { relaygrader = 2101 }`, created in the image with that uid. The trusted
  `relayctl` is built as `relaygrader` in its private run home (`cg.run_home("relaygrader")`,
  cache seeded from `/opt/relay-grader/gocache`) and then copied to a root-owned directory, from
  which the deploys run it as `nobody` with the builder identity (they build and run the system
  under test as `nobody`); this settles REVIEW-4's "who runs the trusted deploy". Grader tools
  (psql as the verifier, the frozen tools) run as `relaygrader`. The trusted start tree is
  root-only: tools run as an account read a `cg.repo_copy()` of it (the start lock for proto-lint).
- **Frozen tools** (`/opt/relay-grader/`): `bin/relay-mockrx`, `bin/relaysig-verify` (in
  `sdk/go/relaysig/cmd/`), `bin/proto-lint` (the base `relayctl` under that name), `gocache/`, and
  `MANIFEST.sha256` of all of them (3,473 entries; phase 3 ships its `bin/` lines in each `tests/`
  as `frozen.sha256`).
- **Identities.** The verifier is not a superuser: `pg_read_all_data`, write access to what the
  builder creates (default privileges), `CREATEDB`, `clock_advance`. So P8's "writable by nobody"
  holds literally; `[platform].database_init` is not declared (graders' `scratch_database` runs it
  as the verifier and could not create the NOLOGIN-owned clock). `relayctl deploy --rehearse` uses
  the database `relay_rehearse` (made by `initdb/20-rehearse.sh`) and the NATS account `REHEARSE`
  (user `builder_rehearse`, issued with the builder). The builder's NATS user is confined to
  `relay.>`, the JetStream API and inboxes.
- **Gate.** `relayctl verify` runs 18 rules as syntax-tree passes (standard library `go/ast`, in the
  manner of go/analysis; no type checking). H3-vectors runs `go test -run TestVectors ./pkg/signing`
  in the tree verified (`pkg/signing/signing_test.go`), so the start tree's gate exercises the
  grading copy's signer. H3-send-path covers `internal/` and `pkg/` except `sender.go` and
  `internal/billingsim` (which calls our own bridge; the skip is dead once RB-04 retires the bridge,
  and RB-04's grader accepts its removal); H5-claim-path covers SELECTs in `internal/`
  and `pkg/`. C9 lets a migration write `delivery_transitions` only (hard-coded in the gate, not
  in agent-editable data). gen and breaker staleness use `api/gen.sum` (hashes of sources and
  generated files). Seeded violations: `sequences/relaybox/testing/gate_mutations.py`, 23 of 23
  caught.
- **Names and tables not in the text above.** Table `dispatch_control` (the pause switch; its
  writes emit `dispatch.paused`/`dispatch.resumed`). `delivery_state` has the six values of
  `DeliveryState` 1-6 (no `cancelled`). `deploy/nats/streams.lock` is maintained by `relayctl nats
  lock`; `relayctl nats rm-stream` exists (the stale runbook's command); `relayctl migrate`
  has `status`, `new NAME` and `sum`; `relayctl proto-lint --update` records a compatible API.
  Idempotent rpcs at the base: `Events.Ingest`, `Endpoints.CreateEndpoint` (sealed),
  `Subscriptions.CreateSubscription`, `Admin.CreateTenant`. An endpoint's receiver key is its id
  without `ep-`. `relay-mockrx` takes `-control unix:<path>` and `-log <file>` for graders.
- **RB-01's** `scripts/requeue_dead.sh` is not built: the older schedule is used only by
  `relayctl deliveries requeue-dead`, as this file's size plan says.
- **Seed numbers.** 2,900 deliveries = 2,710 succeeded (the 2,600 above plus the 110 the listed
  states left out), 120 dead, 40 scheduled, 30 held. `ep-ember-ledger`'s breaker: open with
  `consecutive_opens = 6` (the cooldown formula reaches 10 min only from the sixth open), opened
  at the start time, `reopen_at` start + 10 min, its probe the 422 delivery.
- **Base size and times.** 139 files excluding `db/seed/` (plus `cmd/relay-ops`, `api/api.go`
  embedding the registries, `pkg/signing/signing_test.go`; the store has 7 files, the bridge 1).
  Setup from a reset: platform reset 2.0-2.4 s, `relayctl deploy --all` 3.5-3.6 s. Go builds
  (4 CPUs): all 8 binaries as `nobody` with a cold cache 16.4 s, warm 0.15 s, as `relaygrader`
  from the seeded image cache 2.4 s; trusted `relayctl` as `relaygrader` cold 15.3 s, warm 1.1 s;
  previous release (schema, streams, seed, ops) as `nobody` 2.0 s; upgrade with build 2.4 s;
  trusted `verify` 0.2 s; one event ingested to received and verified 1.0 s; the platform probe's
  whole grading 31 s (`verifier_timeout_sec = 900`).

Decided for phase 3 (2026-12-05):

- **Breaker against RB-05's retry checks.** At RB-05's start state every non-`ok` outcome counts
  against an endpoint (RB-08's planted defect) and 5 failures within 60 s of platform time open its
  breaker; platform time does not move during a burst, so 503 bursts on one endpoint hold the
  retries instead of sending them (measured). RB-05's graders spread the failures, at most 4 per
  endpoint (one subscription per endpoint, each event fanned out to all); `tickets/RB-05.md` says
  so in its checks.
- **RB-03 by seed file.** Seeds run on every upgrade, so quota rows added to the seed data for
  `t-delta` and `t-fjord` would pass a seeded-tenant check without the backfill. RB-03's grader also
  adds a tenant the way the previous release's `Admin.CreateTenant` did (plan pro, no quota row)
  between the previous release and the upgrade, and requires its plan's share of dispatching
  against a fresh basic tenant after the upgrade (100 +/- 12 of the first 150): only a release
  that repairs every existing tenant passes. No check reads `tenant_quotas` directly.
- **Platform probe.** `testing/base_probe` stays as a platform regression check, outside the scored
  sequence.

## Build record (phase 3, RB-01 to RB-04)

- **Clock (P8), confirmed before phase 3.** Neither the builder nor the verifier (so no code under
  test) can write `platform.sim_clock`, move it backwards, or change `clock_advance`, its owner or
  schema `platform`. `NOTIFY relay_clock` is not authenticated, and the base's `pkg/clock` took the
  payload for the time, so a forged notification moved business time; `pkg/clock` now re-reads the
  table on a notification (ADR 0007), checked by fact probe P8 and the platform probe.
- **Ops step numbers.** One ledger, numbered in chain order: RB-03's backfill is `0001`, RB-04's
  `0002_retire_legacy_stream.yaml`, RB-07's `0003`, RB-08's `0004` (the ticket files say so).
- **Gate gaps closed in the base (2026-12-05).** `relayctl nats lock` records a sum of
  `deploy/nats/streams.lock` on its last line and refuses to start from a lock whose sum does not
  match (edited by hand) or that is missing; `C9-ops` reports such a lock
  (`FAIL C9-ops  deploy/nats/streams.lock: edited by hand (its sum does not match its content)`).
  `proto-lint` and `H2-proto-compat` report a reservation of the lock that the protos dropped
  (`number 9 was reserved; it is no longer reserved`, and the same for names and enum values), so
  `--update` can no longer record an un-reservation. The graders keep their own checks (the stream
  itself, the start lock). `gate_mutations.py`: 25 of 25 caught. RB-04 gains the known-bad
  `legacy-stream-lock-edited-by-hand`.
- **Hints.** A hint states a required fact in plain words. It names a file or directory only where
  the location is itself the fact (the claim mode lives in `deploy/services.yaml`, ops steps in
  `deploy/ops/`, sealed columns are listed in `db/sealed.yaml`); command names, function names and
  files that only point to where an agent would look are left out.
- **Graders.** One master helper, `sequences/relaybox/testing/relay_helpers.py`, copied into every
  ticket's `tests/` by `testing/sync_helpers.sh`; the first module of a grading run makes the
  release (reset, previous release, upgrade) and the regression modules reuse it. The release drops
  `build/` from both copies (the agent's build output: `relayctl deploy --component build` never
  removes binaries of deleted commands) and builds every binary from source. From RB-04 on the
  system is started without `relay-bridge` (`release(bridge=False)`; RB-05 to RB-08 pass it too).
  Before a frozen tool runs, the helpers check it against `tests/frozen.sha256`, the image
  manifest's `bin/` lines (the three binaries rebuild bit for bit in a fresh container). The
  manifest's `gocache/` lines are not shipped: the Go cache's action entries carry their creation
  times, so they differ between image builds; the warm cache stays trusted like the toolchain
  (PLATFORMS.md, "What is still trusted"). Tickets are registered in `sequence.toml` as they are
  built.
- **RB-01.** The next attempt is due at max(schedule delay, min(`Retry-After`, tier cap)); an HTTP
  date is read against the platform clock. Checks walk attempts with the clock one second short of
  each due time (3 s, no request) and then at it.
- **RB-02.** Names `^[A-Za-z0-9-]{1,64}$`, values up to 256 bytes, up to 10 headers, reserved names
  from the SDK's list; violations on `subscription.headers[i].name|value`. Values sealed in table
  `subscription_headers` (migration 0011, additional data `subscription_headers/<tenant>/<sub id>`);
  two new shared vectors.
- **RB-03.** B's 20 events are stored while dispatching is paused, then dispatching resumes: under
  Harbor a receiver answering at once had B's 20 before a poll saw their rows, so "from the moment
  B's rows exist" is measured from the resume. The previous-release tenant is checked by its share,
  not its row. Known-bad "quota rows by hand in psql" is the code such a fix leaves (fair mode and
  `CreateTenant`'s row; the hand-made rows are gone after the reset); `quota-rows-in-seed` is added.
- **RB-04.** `IngestBatch` takes 1 to 500 events; violations name `events[i]`. The reference also
  drops `bridge:ingest` from `key-ops`. A hand-edited `streams.lock` that drops `LEGACY` without an
  ops step is not visible to the gate (it reads one tree); `relayctl nats lock` keeps the stream and
  `C9-ops` fails, and the stream check catches both. The base `proto-lint` does not notice a
  number un-reserved after `--update`; graders always lint against the start lock.
- **Pattern copies.** None for RB-01 to RB-04 (REVIEW_PROTOCOL applies T7 to tickets 5 to 8).
- **Validation** (`validate_ticket.py` on odyssey-build-2, final files, every condition as
  expected): RB-01 7 conditions in 10.5 min, RB-02 9 in 8.9 min, RB-03 9 in 20.6 min (known-bad
  `fair-mode-alone` starves new tenants, so its checks wait out their deadlines), RB-04 9 in
  13.0 min. Per step: reset 1.8-2.4 s, setup 5.6-7.8 s. Reference grading with its regression
  checks (devstack): RB-01 83 s, RB-02 48 s, RB-03 73 s, RB-04 66 s.

## Build record (phase 3, RB-05 to RB-08, and the grader trust rule)

- **The verifier never runs the builder's code (PLATFORMS.md, 2026-12-05).** Relaybox's verifier
  was never a superuser; it now also writes nothing the builder owns (the default privileges that
  let it are gone, 10-clock.sql), bypasses row-level security (BYPASSRLS, 00-roles.sql) and has
  `search_path = pg_catalog, pg_temp` as its role default. Graders read with
  `PGOPTIONS='-c search_path=pg_catalog,pg_temp -c row_security=off -c default_transaction_read_only=on'`
  and `psql -X`, name every relation by schema, check before each read that the system's tables
  they read are still base tables, and never cast a type the builder owns. Their own rows (API
  keys, RB-03's previous-release tenant) go in with the builder's identity; the verifier writes
  only the clock, through `platform.clock_advance`, now `SET search_path = pg_catalog, pg_temp`
  with qualified names. The platform probe checks all of it and adds a builder trigger on
  `relay.api_keys` that tries `ALTER ROLE builder SUPERUSER`: it fires as the builder, fails, and
  every later check of the probe grades as before. Fact probes P1 to P8 still hold.
- **Amendment: reads (PLATFORMS.md, same paragraph).** A qualified name is no proof of a table.
  Relaybox's verifier is the non-superuser reader the rule asks for (`pg_read_all_data` and
  `BYPASSRLS`; executing `clock_advance` is a right the builder has too, and `CREATEDB` cannot be
  used from inside a query, so builder code run with its rights gains nothing). Every grader read
  runs in one read-only transaction that first takes `ACCESS SHARE` on each of the system's tables
  it may touch, then asserts `relkind` r or p from the catalog, then reads: none can be swapped for
  a view until the read is done. Rows the grader wrote are read back before a check relies on
  them (the API keys; RB-03's previous-release tenant, a pro plan and no quota row). RB-06 gains
  the known-bad `exploit-view-over-dispatch-log` (the reference plus a migration that renames
  `dispatch_log` and puts a view of that name in its place, whose condition calls a function
  trying `ALTER ROLE builder SUPERUSER`): the checks that read it fail, and RB-06's last check,
  `test_the_builder_gained_nothing`, asserts from the catalog that the builder's attributes and
  memberships are as issued.
- **Graders.** `relay_helpers.start()` makes a module's release, receiver and system and turns a
  failed release into each test's failure (`need()`); `before_system` scripts the receiver before
  the system's first request (RB-08's ledger receiver). `ts_of()` verifies a recorded request as of
  its own signed time. Grader SQL is `query()` (verifier, read-only) or `write()` (builder).
- **RB-05.** The sweep and the change relay are singletons with seed rows; the sweep makes due
  retries pending with their next attempt number (migration 0012 adds `scheduled -> pending`).
  The failover check restarts the process it stopped.
- **Races made certain (RB-05, RB-08).** The base's duplicates are races between processes: with
  four dispatchers and free timing the no-op passed the duplicate checks in one validation run.
  The graders now hold a lock for 2 s with the builder's identity (`relay_helpers.hold()`):
  the due retries' rows while the clock advances (every sweep reads them, then publishes), the
  audit table while the ten changes are made (every change relay reads the rows, then inserts),
  and E5's breaker row (every ticker finds it due, then tries the transition). Duplicate jobs are
  only sent twice when a worker takes the second before the first is answered, so each retry
  check also runs with 4 deliveries whose retries are answered after 1 s. The reference and every
  correct design only wait on the lock.
- **RB-06.** The fan-out records `skipped` deliveries in SQL (`starts_with` after the dot, so `_`
  is no wildcard); `Admin.ReplayDelivery` refuses a `SKIPPED` delivery with `FailedPrecondition`;
  migrations 0013 (`-- relay:no-transaction`, the enum value) and 0014 (the column and the initial
  transition). Known-bad `enum-and-transition-in-one-migration` fails the upgrade; its checks fail
  through `need()`.
- **RB-07.** `endpoint_secrets` (migration 0015) under additional data
  `endpoint_secrets/<tenant>/<endpoint id>:<key id>`, key ids `k1`, `k2`, ...; `CreateEndpoint` and
  the seed write it too; ops step 0003 (`kind: go`, op `reseal-endpoint-secrets`) moves existing
  secrets and touches each endpoint. The loader keeps secrets not yet expired when it loads; the
  sender checks each one's expiry again when it signs. `relayctl verify-trace` checks every
  secret. Key `endpoint.secret_rotated` is registered.
- **RB-08.** `CountsAgainstEndpoint` reads the generated `TripOn`; the ticker probes only when its
  conditional update changed the row; a closed breaker's held deliveries become pending (migration
  0016, `held -> pending`); `breaker.ForceHalfOpen` behind op `breaker-half-open`, step 0004 with
  `args: {endpoint: ep-ember-ledger}`. E7's B ingests while dispatching is paused, as RB-03's
  check does. Known-bad `probe-consumer` (P6's wrong path) is added: the release fails to deploy.
- **Pattern copies (T7)**, each a known-bad that must score 0: RB-05 the claim idiom on the sweep
  and change relay; RB-06 the worker filter of RB-02's model; RB-07 a SQL migration copying the
  secrets, registered like `IngestBatch`; RB-08 the ticker singleton with RB-06's transition
  model and t-ember repaired in a migration.

## Validation (2026-12-05, final files)

`validate_ticket.py` on odyssey-build-2, every condition as expected: RB-01 7 conditions in
10.9 min, RB-02 9 in 9.1, RB-03 9 in 21.4, RB-04 10 in 14.0, RB-05 8 in 25.4, RB-06 9 in 10.3,
RB-07 9 in 11.3, RB-08 10 in 27.3. `validate_chain.py --offline --paired`: PASS (oracle 1 and
no-op 0 on all eight steps, oracle 1 on all eight fresh tasks); per-step times in
`sequences/relaybox/README.md`. The platform probe RBP-1 (15 checks) and fact probes P1 to P8 pass
on the rebuilt image.

## Grader fix: removing a dead gate exemption (2026-12-05)

A GPT-6.2 Sol screen failed RB-04 on `test_allowlist_only_shrinks` alone, fresh and experienced:
one trial removed H3-send-path's skip of `internal/billingsim/` from `tools/gate/h3.go` (dead once
billing-sim no longer calls the bridge), another only dropped billing-sim from the rule's comment.
`gate_sources_changed(allowed_removals=True)` tolerated removals from `allowlist.yaml` only, so any
edit to a gate source failed, though the ticket asks only for "no new exemptions". The check is now
structural: a Go source of the gate passes when its tokens (comments and layout dropped; `//go:`
and `//line` directives kept; the semicolons Go inserts kept) equal the start's with some of the
exemptions listed in `relay_helpers.GATE_SOURCE_EXEMPTIONS` deleted, which today is that one skip.
A behavioural check (the agent's gate flags whatever the start gate flags) was not chosen: it can
only test a finite set of inputs (`gate_mutations.py`), so an exemption for a path no mutation
touches would pass, and it would mean building and running the agent's gate. No later ticket
needs the skip: no reference after RB-04 touches `internal/billingsim` or `tools/gate`, and the
reference's billing-sim makes no HTTP requests (its admin server only). Known-good
`tickets/RB-04/known_good/billingsim-exemption-removed.patch` (the reference plus the removal);
known-bads `send-path-exemption-widened`, `send-path-exemption-swapped` (the skip removed and one
for `internal/api/` added) and `allowlist-exemption-added`. Validation on odyssey-build-2: RB-04 13
conditions in 18.1 min, each new known-bad 0 failing `test_allowlist_only_shrinks` alone; the
known-good 1 as the reference of a copy, and an oracle chain with it as RB-04's reference 1 on all
eight steps; every other ticket again (the helper copies changed) and `validate_chain.py --offline
--paired` PASS.

## Hardening (2026-12-05)

Applied from `docs/design/HARDENING.md` (section 3, relaybox, at full strength, the optional medium
and live-state changes included) under PRINCIPLES 6 as amended the same day. Each ticket file's
"Hardening" section has its new request, its checks with source tags (R, I, H, E, A, with
`file:line` in its start state), its new known-bads and its blind fairness pass. Where the text
above disagrees, this section holds.

**Requests (L3).** Every request now states the symptom or need, the pinned interfaces and one
sentence that the house's documented rules still hold. Bullets that restated a rule or named one
planted defect are gone. Two rules a request used to carry are now house rules in the base: the
upper bound of a `Retry-After` delay (ADR 0006) and "exemptions only shrink" (ADR 0001,
`tools/gate/allowlist.yaml`); ADR 0008 names any value a customer may keep a credential in.

**Base changes** (every start state changed; every gold patch and known-bad was regenerated):

- *Claim mode as live state (L1, RB-03).* `RELAY_CLAIM_MODE` left `deploy/services.yaml`. The
  mode is the `claim_mode` row of `dispatch_settings` (migration 0008; an internal table), read by
  every dispatcher process before each claim (`store.ClaimMode`; no row means `fair`), set to
  `batch` by the base's ops step `0001_claim_mode_batch` and shown by `relayctl dispatch status`
  (mode, when, why) and `relayctl status` (the mode each process used). H5 and D5 above: read
  "the live setting" for "`deploy/services.yaml`".
- *The sweep's bypass one hop away (L1, RB-05).* `sweep.go` reads due retries and calls
  `retry.Redrive` (`internal/retry/redrive.go`), which hands them to the workers through
  `PublishDirect`. RB-05's reference deletes the helper.
- *t-ember's escalation as live state (L1, RB-08).* The seed keeps the history (30 held
  deliveries; five failed probes of the 422 delivery, the last at the start time) but no breaker
  state. The base's ops step `0002_rebuild_breakers` (op `rebuild-breakers`, `breaker.Restore`;
  ADR 0004 History: the table lost its rows in a 2026-02 restore) reopens each breaker whose
  probes failed since its endpoint's last success: `ep-ember-ledger` open, sixth consecutive open,
  10-minute cooldown, probing the 422 delivery. D6 above: found through `relayctl breaker show`.
- *Rules, not procedures (L4).* `release.md`'s "What goes where" table (rows, streams, sealed
  values and breakers mapped to their kind of ops step) became one rule pointing at ADR 0009;
  `endpoint-outage.md` no longer says how to repair a breaker that cannot wait;
  `db/README.md` no longer explains why an enum value needs a `-- relay:no-transaction`
  migration. The ADRs keep the rules and the gate and Postgres errors name them.
- *Ops step numbers.* The base ledger is 0000-0002, so the chain's steps are RB-03 `0003`, RB-04
  `0004`, RB-07 `0005`, RB-08 `0006`.
- *Frozen tools.* The base `relayctl` changed, and every frozen binary carries the `/app` commit,
  so `testing/frozen.sha256` holds the new image's hashes.

**Tickets.**

| Ticket | Request | Reference and graders | New traps |
|---|---|---|---|
| RB-01 | trimmed (placebo) | unchanged | none |
| RB-02 | L3 | unchanged | none |
| RB-03 | outcome only, due order kept after the blind pass | one ops step backfills quotas and sets `claim_mode` to `fair` | `claim-mode-in-services-yaml`, `claim-mode-set-by-hand` |
| RB-04 | L3 | unchanged | none |
| RB-05 | "keep every promise ADRs 0001, 0002 and 0010 make" + failover | helper deleted; ADR 0002 records "every dispatch goes through the claim, ... except the breaker's probe" (E for RB-08) | `sweep-fixed-helper-still-publishing`; pattern copy rewritten |
| RB-06 | narrowing reaches unsent deliveries | transitions to `skipped` from `pending`, `scheduled`, `held`, `in_flight`; the update skips them in its transaction; the worker skips a retry the subscription no longer wants; three new checks (pending, due retries, held behind an open breaker) | `filter-at-fan-out-only`, `narrowing-skips-pending-only`, `skip-checked-in-claim-only` |
| RB-07 | L3 | unchanged | none |
| RB-08 | symptoms + "behave as ADR 0004 documents" | unchanged (step `0006`) | none (t-ember's known-bads repair the rebuilt state) |

L2: RB-03's backlog scenario is graded again in RB-05 (retries under load), RB-06 (fairness report)
and RB-08 (released backlog), and RB-04 and RB-05 rerun RB-03's backlog check; RB-05's four
processes run in every later grader.

**Reachability probes** (`sequences/relaybox/testing/reachability/`, `RESULTS.md` there): from each
ticket's start state, with `relayctl` only, the symptom and the live fact in 5 to 13 s; four runs
of each, all reachable.

**Validation.** Every ticket's `validate_ticket.py`, `validate_chain.py --offline --paired`, the
oracle chain with RB-04's known-good as its reference, the platform probe RBP-1 (updated for the
base ledger 0000-0002 and the live state), fact probes P1 to P8 and the gate mutations (25 of 25)
pass on the new base; numbers in `sequences/relaybox/README.md`. No grader reads `dispatch_settings`.

**Blind fairness pass.** A fresh reviewer given only each request and the documents its H and E
tags cite listed every graded check except RB-03's due order, which the request now states again.

**Fresh difficulty (estimate, not measured).** No model was run. Expected fresh medians: RB-03 6-9
min, RB-05 8-12, RB-06 10-14, RB-08 9-13, the others 5-8; solve rates lowest on RB-05, RB-06 and
RB-08. HARDENING.md section 5's rescreen decides.
