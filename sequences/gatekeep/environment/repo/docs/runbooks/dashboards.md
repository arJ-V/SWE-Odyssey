# Dashboards and explain

What operators look at while nothing is paging, and how to ask the gateway why it decided a
request. Alerts are in [alerts.md](alerts.md); the metrics are declared in `gateway/metrics.toml`
and scraped from `GET /admin/metrics` on the admin listener (header `X-GK-Admin-Token`).

## Rules

- A panel shows a declared metric (C5). `cargo test -p gk-core --test alerts` checks that this
  file and alerts.md name only metrics the registry declares, so a panel for a metric that does not
  exist fails before it ships.
- Metrics are per process: they start at zero when the gateway restarts, and a counter that falls
  is a restart, not a correction (`gk_core::metrics::scrape::increase` reads them that way, as
  Prometheus does). Panels show rates and increases, never raw counter values.
- Metrics count; access records say who and what. A panel that needs a credential, a path or a
  correlation id is a query of `audit.access` (`gatectl traffic`), never a new label
  (`gk_core::metrics::catalog` refuses per-credential labels).
- The admin listener is for operators. Its token is never put in a dashboard's browser-side
  configuration; the monitoring stack scrapes with its own copy.
- The explain endpoint answers from the snapshot in force. It is the gateway's view now, not a
  record of what happened: what happened is the access record, and a replay shows both.

## Panels

### Traffic

- Answers by status: `gk_requests_total`, rate per `status`, stacked; 5xx on its own axis.
- Upstream failures: `gk_upstream_failures_total`, increase per `upstream` over 5 minutes.
- Configuration in force: `gk_snapshot_generation`. It steps up at every deploy, reload and
  console write that notifies; a generation that does not move after a deploy means the gateway
  did not hear the notification (`POST /admin/reload`, then read its log).

### Policy and limits

- Denials by deciding layer: `gk_policy_denials_total` per `layer`; `none` (no layer decided)
  in its own colour, since a rise there is coverage lost rather than a rule working.
- Bundles that failed to compile: `gk_policy_reload_failures_total` per `layer` and `bundle`
  (shown when the gateway exports it; until then the gateway's log is the only source).
- Refusals by limiter: `gk_limit_refusals_total` per `limiter`.

### Tenants

- In flight by tenant: `gk_tenant_inflight`, the ten largest. A request counts from admission
  until its response body has ended, through `gk_core::metrics::inflight` guards; a limiter that
  holds requests in flight should hold its guard for exactly as long as its grant, or the panel and
  the refusals tell different stories. Tenants with nothing in flight do not appear.
- Per-tenant traffic and refusals are not metrics: `gatectl traffic --tenant <t> --group-by code`.

### Records and diagnostics

- Access records dropped: `gk_access_records_dropped_total`. Any value above zero on the day
  is a gap in metering and in the history (alerts.md, `access-records-dropped`).
- Explain calls: `gk_explain_requests_total` per `answer` (`forward` or `refuse`). Explaining
  is cheap, but a steady stream of calls means a tool is polling it, and tools read the access
  records instead.

## Explaining a decision

`GET /admin/explain` on the admin listener runs a request through the checks that decide before an
upstream sees it, on the snapshot in force, and answers JSON: the route (and whether it is one of
the gateway's own), each slot's step in order (`normalize`, `auth`, `tenant`, `limits`,
`policy`, each `pass`, `refuse` or `skip`), every rule of every bundle in force with the
conditions it misses, the engine's decision, and the answer: forwarded or refused, the refusal's
status and code, the deciding bundle (`decided_by`, as access records keep it) and the deciding
rule (which they do not).

- It takes the canonical path, as an access record's `path` holds it; it does not normalize a raw
  target. Limits are not consulted, nothing is admitted, no record is written.
- The credential is named by an access record's actor (`actor=key:<tenant>/<name>` from the
  snapshot, `actor=token:<jti>` from `gk.tokens`), or described in full (`kind=token|key`,
  `tenant`, `scopes`, `name` or `jti`, `prefix`), which explains credentials that were never
  issued: what a scope change would do before it is made.
- `correlation_id=<id>` alone replays an access record: its method, path and actor on today's
  snapshot, with the record's own status, code and `decided_by` beside the answer and
  `same_bundle` saying whether the same bundle version decides now. A record refused before
  routing or before authentication cannot be replayed; its code already says why.
- `trace_agrees` says whether explain's per-rule trace reaches the decision the engine made.
  `false` is a fault in explain, or an engine rule explain does not know (a bundle that cannot be
  enforced decides before any rule); the engine's `decision` is the gateway's answer either way.
- A Basic login is not explained: explain takes tokens and API keys.

Example, from a workstation:

```
curl -s -H "X-GK-Admin-Token: $GK_ADMIN_TOKEN" \
  'http://127.0.0.1:9901/admin/explain?path=/t/t-devco/orders/42&kind=token&tenant=t-devco&scopes=orders:read'
```

The answer for that request names `route/orders@1` and `route/orders:orders-read`; the same
request for `/t/t-devlab/orders/42` is refused by the tenant layer, and the trace shows the
route layer would have allowed it.
