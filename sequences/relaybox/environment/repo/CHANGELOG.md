# Changelog

Releases are named by month. Each lists what changed for customers and for operators; internal
refactors are left out unless they change how the system is run. Migrations and ops steps are named
where a release has them.

## 2026.02

### Customers
- **Portal API** (`relay-portal`, ADR 0019): endpoints and subscriptions, "Send test event", the
  message log, and an attempt viewer that shows each attempt's request with header values redacted.
- **History imports** (`Events.Import`, ADR 0017): batches of past events with `occurred_at`, paced per
  import, with `RetryInfo` on `RESOURCE_EXHAUSTED`.
- **Python and TypeScript SDKs** (`sdk/python/relaysig`, `sdk/ts/relaysig`), passing the same vectors
  as the Go SDK; WSGI and Node helpers; helpers that sign test requests.
- Guides for receivers (docs/guides/).

### Operators
- **Replay jobs** (ADR 0016): bulk replays and dead-letter redrives over a window, paced, resumable,
  with every delivery's outcome recorded. `relayctl replay`.
- **Metrics and alerts** (ADR 0018): process metrics on `RELAY_METRICS_ADDR`, `relay-exporter` for the
  database's, `deploy/alerts.yaml`, `relayctl top`.
- Test sends are limited to 10 a minute per endpoint (docs/postmortems/2026-02-05-portal-test-send-flood.md).
- Migrations 0013 (imports), 0014 (replay jobs), 0017 (the portal's test sends, the message log's
  index).

## 2026.01

### Customers
- **Audit export** (ADR 0013): a tenant's audit trail pushed to its SIEM, in JSON lines or CEF, in seq
  order, acknowledged per batch.
- Usage per day in the API (`Meter.GetUsage`).

### Operators
- **Metering** (ADR 0012): `relay-meter` counts what is billed from the dispatch log and replays,
  closes each platform day and exports it to finance as a signed request. `relayctl usage`.
- **API keys in the console** (ADR 0011): create, scope, revoke and roll keys, with notes; key usage;
  `relayctl keys stale` for the quarterly review (docs/runbooks/key-review.md).
- Tenants and their contacts in the console: `relayctl tenants`.
- Migrations 0011 (key details, key usage), 0012 (contacts), 0015 (metering), 0016 (audit export).

## 2025.12

### Operators
- **The operator console** (ADR 0011): plans, quotas, expedite lanes and breaker policies through the
  `Console` service and `relayctl`, every change recorded.
- **Expedite lanes** (ADR 0014) and **breaker policies** (ADR 0015).
- **The ops ledger** (ADR 0009): live changes ship as numbered steps in `deploy/ops`, applied once per
  system; `relayctl ops list`. Rehearsals run on a copy of production.
- The migrations of 2025 squashed into the baseline 0001-0010.

## 2025.10

- Expired idempotency rows are removed (docs/postmortems/2025-10-14-idempotency-table-bloat.md).
- `RELAY_LEASE` and `RELAY_ACK_WAIT` are settings rather than constants.

## 2025.08

- **Dispatcher loops** (ADR 0010): every loop is declared as running in every process or under a
  lease; `relayctl status` shows which process runs what.
- Streams declared in `deploy/nats/streams.yaml` and locked
  (docs/postmortems/2025-08-29-jetstream-disk-full.md).

## 2025.06

- **The platform clock** (ADR 0007): business time from one clock in the database; signatures, retry
  schedules and cooldowns follow it (docs/postmortems/2025-06-17-clock-step-rejected-signatures.md).
- `relayctl verify` gains C1-clock.

## 2025.05

- **Fair dispatch** (ADR 0002): deliveries claimed per tenant by weight, in due order per tenant, with
  quota rows made at tenant setup. The batch mode stays available.

## 2025.04

- **Signed headers** in the signing format's specification and the Go SDK (docs/signing.md):
  `X-Relay-Signed-Headers` and the header lines of the canonical string.
- **Sealed values** (ADR 0008): endpoint secrets and stored responses that hold a secret are encrypted
  and bound to their row.

## 2025.03

- The gRPC API (ADR 0005): `Subscriptions`, `Endpoints`, `Events.Ingest`, `Admin`, with the rpc
  registry and the idempotency interceptor.
- The outbox and versioned configuration (ADR 0001); the circuit breaker (ADR 0004); the retry
  schedule (ADR 0006).
- The v0 HTTP API kept behind `relay-bridge` for callers not yet on gRPC.
