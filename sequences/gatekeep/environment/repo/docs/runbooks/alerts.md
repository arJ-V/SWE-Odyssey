# Alerts

The gateway's alert rules live in `deploy/alerts.toml`, written against the metrics registry
(`gateway/metrics.toml`, C5) and rendered as PromQL for the monitoring stack
(`gk_core::metrics::alerts::Alert::expr`). Each rule links to its section below. Dashboards and
the explain endpoint are in [dashboards.md](dashboards.md); incidents themselves are run by
[incident-response.md](incident-response.md).

## Rules

- A rule names a declared metric, only labels that metric declares, and a section of this runbook.
  `cargo test -p gk-core --test alerts` holds `deploy/alerts.toml`, this file and dashboards.md to
  the registry; a deploy whose tree fails it does not ship.
- A metric an alert reads is a contract like an error code. Renaming it, dropping a label or
  changing what it counts changes the alert: change both in one release, and the test says where.
  Removing a metric removes its rules and its sections here in the same change.
- A rule written before its metric exists says so in `pending`, with the reason. The check skips it
  until the metric is declared, and from then on holds it like any other rule; drop `pending` in
  the release that declares the metric.
- `page` means someone acts now, at any hour; `ticket` means the owning team looks within a working
  day. A rule that pages and is routinely acknowledged without action becomes a ticket rule, with
  the reason in its section. Never raise a threshold or lengthen a window during an incident to
  make a page stop.
- Thresholds come from the access history of an ordinary fortnight, not from the limits: an alert
  says that something changed, the limits say what a tenant may do. A section records the reason
  for its numbers.
- Every page gets a line in the incident channel naming the rule and its group (`upstream`,
  `layer`, `bundle`, ...). The decision of what happened comes from the access records
  (`gatectl traffic`) and the explain endpoint, never from the metric alone: metrics count, records
  say who and what.
- Metrics never carry a label per credential or per request (`gk_core::metrics::catalog`): a rule
  that needs to know who did something is a query of the access records, not an alert.

## The alerts

### server-errors

More than 2% of the gateway's answers over ten minutes were 5xx (`gk_requests_total`, status
`5*`, at least 200 answers). It counts every cause on the proxy listener: an upstream that is down or
unconfigured (502 `upstream_unavailable`, `upstream_unknown`), a snapshot that cannot be rebuilt
(503 `reload_failed`), the gateway's own faults (500 `internal`), and what upstreams answer
themselves.

- The first question is whether the gateway or an upstream answered. `upstream-failing` firing at
  the same time names the upstream; without it, the gateway's log and the access records' `code`
  for the 5xx answers do.
- A 5xx the gateway produced is never "expected". If a release made it, roll back first
  ([release.md](release.md)), then read why.
- 2% over 200 answers is set so that one upstream's brief restart in a quiet hour does not page.

### authentication-failures

More than 15% of requests over fifteen minutes were 401 (no credential, an invalid or expired
token, an unknown key). A ticket: it is usually one integration misconfigured, sometimes a key
rotation whose tenants were not told.

- Read who: the access records of the 401s grouped by `actor_tenant` and `code`. A tenant whose
  calls all fail after a rotation is the rotation's problem ([key-rotation.md](key-rotation.md)),
  not the tenant's.
- A rise of `token_revoked` after a revocation is the revocation working; the tenant is told, the
  alert is not tuned for it.
- Never turn an authentication refusal into anything softer to clear this alert.

### upstream-failing

An upstream failed or timed out more than 25 times in five minutes (`gk_upstream_failures_total`,
per `upstream`). Pages: tenants see 502.

- The gateway does not hide failures; it answers what the upstream did. The fix is the
  upstream's, and the gateway's part is to keep answering everything else.
- Check `connect` in `gateway/upstreams.toml` against where the service runs before anything
  else: a moved service with a stale address looks exactly like a dead one.
- Do not raise upstream timeouts during the page. A timeout change is a release with its reason.

### upstream-flapping

An upstream failed more than 60 times in six hours without paging. A ticket for the service's
owners, with the hours and the access records' `route`s that saw the failures. Repeated flapping
of the same upstream twice in a month is raised at the weekly review.

### policy-bundle-not-compiling

A snapshot rebuild could not compile an active policy bundle (`gk_policy_reload_failures_total`,
per `layer` and `bundle`). Pages: the gateway's compiler is the second check of ADR 0003, and a
bundle it refuses is policy that is not in force as written.

- Read the reason in the gateway's log (`policy: bundle <layer>/<name> v<N>: ...`) and compare
  `GET /admin/snapshot` with `bin/gatectl policy status`: which version is active and which is
  enforced.
- The fix is a new version of the bundle that compiles (runbook
  [policy-deploy.md](policy-deploy.md)); a deployed version is never edited.
- Pending: compile failures are logged today and not counted, so this rule waits for its metric.

### policy-undecided-surge

More than 50 requests in ten minutes were refused because no policy layer decided
(`gk_policy_denials_total`, layer `none`). No layer deciding is a deny by design, so this is a
route or a credential that policy no longer covers: most often a deploy that retired a rule
something still relied on, or a new route whose bundle was not deployed with it.

- Find the requests: access records with `code = policy_denied` and no `decided_by`. Explain one
  of them by its correlation id (dashboards.md, "Explaining a decision"): the trace shows the
  rules that nearly matched and what each missed.
- A rule is put back only by a new bundle version through review, never by a push to production.

### policy-denials-surge

Policy rules denied more than 10% of requests over thirty minutes (`gk_policy_denials_total`
with a deciding layer, against `gk_requests_total`). A ticket: a tenant integration probing
paths it may not read, or a bundle version narrower than intended.

- The access records' `decided_by` names the bundle and version that denied; the explain endpoint
  names the rule. A version deployed in the window is the first suspect.
- A surge of one tenant's credentials against another tenant's data is a security question first:
  follow [incident-response.md](incident-response.md) before tuning anything.

### limit-refusals-surge

A limiter refused more than 1500 requests in fifteen minutes (`gk_limit_refusals_total`, per
`limiter`). A ticket: limits doing their job look like this too.

- Read who before anything else: refusals are audit entries with the limiter's `fields`, and access
  records with the refusal's `code`. One tenant over its limit is the limit working; many tenants
  at once after a deploy is the deploy ([limits-tuning.md](limits-tuning.md)).
- ADR 0005 holds: no deploy resets or loosens a limit to make refusals stop. A limit is changed
  through `gateway/limits.toml` with its reason, like any release.
- Refused requests are never billed ([metering.md](metering.md)); a surge does not need a billing
  correction.

### tenant-crowding

One tenant has more than 48 requests in flight through the gateway (`gk_tenant_inflight`, the
largest per `tenant`). A ticket: whatever the tenant's own allowance, one tenant holding that many
connections to the upstreams is a capacity question for the upstreams' owners. The gauge counts
from admission until the response body ends, so slow downloads count for as long as they run.

### access-records-dropped

The gateway dropped access records because the database could not take them in time
(`gk_access_records_dropped_total`, ADR 0010). Pages: the records are what metering bills from,
what the audit export ships and what every investigation reads; a gap cannot be refilled.

- The cause is the database: its connections, its disk, a lock on `audit.access`. The gateway keeps
  serving; it does not wait for records.
- Note the window of the gap in the incident channel. Finance is told which days of
  [metering.md](metering.md) exports are short before they are sent.
