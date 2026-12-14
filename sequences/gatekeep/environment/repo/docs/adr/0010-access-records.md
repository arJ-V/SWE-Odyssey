# ADR 0010: Access records

Status: accepted (2026-02)

## Context

The gateway's log has an access line per request, but logs rotate and live on one machine, and
they cannot answer the questions support and security bring: who read this tenant's data last
night, which credential called this route, what did this partner send us, which bundle let this
request through. The audit trail (ADR 0005) is the tenant's view of what concerned them; it is not
a record of traffic.

## Decision

Every request the proxy listener routes gets one **access record** in `audit.access`, a table of
the platform's audit schema (the gateway may insert and read, nothing else; `docs/architecture.md`).
The gateway's own routes (`/healthz`, the child endpoint) are not recorded.

| Field | What |
|---|---|
| `at` | business time the request arrived (ADR 0007) |
| `correlation_id` | as in `X-GK-Correlation` |
| `method`, `raw_target` | as the client sent them, the query included |
| `path` | the canonical path the slots decided on (ADR 0004); empty when the request was refused before routing |
| `route`, `tier` | the route it matched |
| `tenant` | the tenant the request is about (the resource tenant, ADR 0002) |
| `actor`, `actor_tenant` | the credential's identity as upstreams see it (`X-GK-Principal`, ADR 0008) and its own tenant |
| `status`, `code` | the answer, and the error code of a refusal (ADR 0006) |
| `decided_by` | the policy decision's layer and bundle with its version, `route/orders@1`; empty when policy did not decide |
| `duration_ms` | real time to the response head |

`decided_by` names the bundle, not the rule: a bundle's version never changes (ADR 0003), so its
source (`gatectl policy show route/orders@1`) says which of its rules applies.

The trace slot opens a request's record and closes it with the answer; the slots in between add
what they decided (normalize: path and route; auth: actor; policy: decided_by). Records are written
in batches every 200 ms of real time, like audit entries, and kept 14 days.

`gatectl traffic` queries and groups them (runbook incident-response.md).

## Consequences

- A record says what the gateway decided, on the path it decided on; `raw_target` keeps what the
  client actually sent.
- Consumers read records, never the log: the finance usage export, support's traffic views.
  Changing what a field means is a change to every one of them.
