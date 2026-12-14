# ADR 0017: Upstream answers and failures

Status: accepted (2026-02; records decisions taken after the retry storm of 2024-10 and the
certificate expiry of 2025-12, `docs/postmortems/`)

## Context

A gateway in front of six services sees every one of their bad days. Two questions come up each
time: should the gateway retry a request an upstream did not answer, and what does it tell the
client when the upstream answered badly? Both were answered by incidents before they were written
down.

## Decision

**The gateway never retries.** `crates/gk-gateway/src/proxy.rs` sends each request once, under the
upstream's `timeout_ms` (`gateway/upstreams.toml`, the time to the response head) and a 2 s
connect timeout. Only the client knows whether its request may be repeated: a retried `POST` of an
order is a second order, and a retried read during an overload is more overload. In October 2024
the gateway did not retry, and orders-svc was still overrun by clients that did.

**No answer is a 502.** A connect failure, a broken connection or a timeout is
`upstream_unavailable` (502), rendered by the trace slot like every house error (ADR 0006), with
the cause in the private detail. It is counted in `gk_upstream_failures_total{upstream}` and
written as an `upstream_failure` audit entry for the tenant (`gk_core::audit::upstream_failure`):
its `detail` names the service, its `internal` holds the cause (ADR 0005). It carries no `Retry-After`: the gateway does not know when the service will be
back, and a guessed value would synchronise every client's retry.

**An answer is the upstream's.** When an upstream answers, whatever its status, the gateway passes
its status and body on, with only the headers `gateway/headers.toml` lets through (ADR 0008). A 503
that files-svc sends is files-svc's 503: it has no house `code`, it is not an upstream failure, and
`gk_upstream_failures_total` does not count it. `gk_requests_total{status}` does, as does the
access record's `status` (ADR 0010). In December 2025 this split hid a failing service from the
upstream alert for an hour; the answer was to watch both counters
(`deploy/alerts.toml`, `server-errors` and `upstream-failing`), not to rewrite upstream answers
into house errors, which would hide the service's own error body from the tenant who needs it.

**Timeouts are the services' contracts.** Each `timeout_ms` is what the service's team promises
(docs/architecture.md, "The upstream services"). Changing one is a release with its reason, agreed
with that team, never an incident lever (runbook alerts.md, `upstream-failing`).

## Consequences

- Clients are told how to retry in the API reference (`docs/api/proxy.md`, "Retrying"): 429 with
  `Retry-After` means wait that long; 502 means back off with jitter; never retry a write that may
  have reached the service without an idempotency key the service understands.
- A request that timed out may still have been carried out by the upstream. Support answers "did
  my order go through" from the service, not from the gateway's 502.
- Requests refused by the gateway and requests the upstream answered with 5xx are both excluded
  from billing (`crates/gk-meter/src/rule.rs`, ADR 0012), for different reasons: a refusal has a
  `code`, an upstream failure has a status of 500 or more.
