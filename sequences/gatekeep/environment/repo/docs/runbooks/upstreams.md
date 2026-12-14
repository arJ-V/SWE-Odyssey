# Upstreams

The six services behind the gateway are other teams' (docs/architecture.md, "The upstream
services"). The gateway's part in their incidents is to say clearly who answered, keep answering
everything else, and change nothing in a hurry. ADR 0017 is the decision; these are the rules for
working with it.

## Who answered

- A 502 with a house body (`{"error": {"code": "upstream_unavailable", ...}}`) is the gateway's:
  the service did not answer within its `timeout_ms`, or could not be reached. It is counted in
  `gk_upstream_failures_total{upstream}` and written to the tenant's audit trail as
  `upstream_failure`, with the cause in `internal` (`bin/gatectl audit tail`).
- Any other status with the service's own body is the service's, passed on. Its access record has
  the status and no `code` (ADR 0010). The upstream counter does not see it; `gk_requests_total`
  does.
- So the first look in an upstream incident is the access records of the failing route grouped by
  status and code (`bin/gatectl traffic --route <id> --since 1h --group-by status,code`; runbook
  incident-response.md). 5xx without a code: page the service's team. 502 with
  `upstream_unavailable`: check reachability before paging anyone.
- `connect` in `gateway/upstreams.toml` is checked against where the service runs before
  anything else (runbook alerts.md, `upstream-failing`).

## What the gateway does not do

- It does not retry, and nobody adds a retry to it during an incident: a retried write is a second
  write.
- It does not rewrite an upstream's error into a house error. The service's body is what the
  tenant's developers need.
- Timeouts are not raised during an incident. A `timeout_ms` is the service's promise; changing it
  is a release, agreed with that team, with its reason in the change.
- No route is pointed at another service to route around a failing one.

## Changing an upstream

- A new service or a moved address is a change to `gateway/upstreams.toml` and, for a new
  service, to `crates/gk-devupstream` so workstations can imitate it (runbook local-dev.md).
  `bin/gatectl deploy --component config` applies it without a restart.
- `authority` is what the service sees as `Host`; `connect` is where the gateway connects. They
  differ on purpose: changing one is not changing the other.
- A service that streams long bodies (files-svc) gets a `timeout_ms` for the response head only;
  the body takes as long as it takes, and its completion hooks run when it ends (ADR 0001).
- Response headers an upstream may send back are listed in `gateway/headers.toml` (ADR 0008).
  A header is added there only when a client needs it, never to pass through debugging.

## After

An upstream incident that tenants saw gets a postmortem (`docs/postmortems/README.md`) even when
the cause was the service's: the gateway's part (what it showed, how long it took to say who
answered) is reviewed with it.
