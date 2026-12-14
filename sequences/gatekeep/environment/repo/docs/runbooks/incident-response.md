# Incident response

First: what is the gateway running?

- `GET /admin/snapshot` (header `X-GK-Admin-Token`): the snapshot's generation, the policy bundles
  and versions it holds, its limiter instances. A deploy has reached the gateway when the
  generation moved.
- `bin/gatectl policy status`: every bundle's versions in the database, the active one, where it
  came from (a deploy, or a push from the console) and whether this repository has its file.
- The gateway's log (on a workstation `.gatekeep/gatekeep.log`): one `snapshot: generation N` line
  per rebuild, and a line for every bundle or limiter it had a problem with; access lines with
  correlation ids.
- `GET /admin/metrics`: requests by status, policy denials by deciding layer, limiter refusals,
  upstream failures.
- `bin/gatectl audit tail [--tenant T]`: the audit trail with `detail`, `internal` and `fields`.

Then: what happened? Production keeps 14 days of access records (ADR 0010), one per request:

```
bin/gatectl traffic --tenant t-birch --since 2d                 # newest first
bin/gatectl traffic --route files-bulk --group-by actor         # who uses a route
bin/gatectl traffic --decided-by route/orders@1 --group-by day
bin/gatectl traffic --tenant t-dune --from-tenant t-acme        # one tenant's credentials on another's data
bin/gatectl traffic --help                                      # every filter and grouping
```

A record names the bundle that decided, not the rule: `bin/gatectl policy show <layer>/<name>@<v>`.
For credentials, `bin/gatectl credentials show <jti | tenant/key name>` (issue date, scopes,
revocation) and `bin/gatectl tenants show <tenant>` (plan, settings, credentials).

Then reproduce with the dev upstreams (runbook local-dev.md): `upstream-requests.jsonl` shows what
an upstream actually received, which is not always what the client sent. A token minted with the
same claims as a production one (`bin/gatectl token mint`) reproduces its requests.

When a tenant reports something, ask for correlation ids (`X-GK-Correlation` on every response).

## Fixing

Fixes go out as releases (`bin/gatectl deploy`), never as hand edits of the database: the next
deploy would undo them. Data a release depends on ships with it as a migration (ADR 0011).

In an emergency, on-call may push a policy version straight to production (`bin/gatectl policy
push <file>`, ADR 0011). A pushed version is pulled into the repository by the next release
(`bin/gatectl policy pull <layer>/<name>`), which supersedes it from then on.

Before releasing something risky, rehearse it on a copy of production: `bin/gatectl deploy
--rehearse` (runbook local-dev.md). On a workstation, `odyssey-reset` puts the database back to
production (then `bin/gatectl deploy --all`).
