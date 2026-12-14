# Postmortems

One file per incident, named by the day it was resolved. Each is blameless and says what happened,
why, and what changed; the rules that came out of an incident live in the ADR or runbook it names,
not here. A postmortem is never edited after review except to correct a fact.

| Day | Incident | Kind | Led to |
|---|---|---|---|
| 2024-03-26 | [The webhooks listing in the admin tier](2024-03-26-webhooks-listing-in-the-admin-tier.md) | a route with the wrong tier | ADR 0019 |
| 2024-10-08 | [Retry storm on orders-svc](2024-10-08-orders-retry-storm.md) | clients retrying a slow upstream | ADR 0017, `docs/api/proxy.md` |
| 2025-03-18 | [Database connections exhausted by the child endpoint](2025-03-18-database-connections-exhausted.md) | connection exhaustion | ADR 0016, runbook database.md |
| 2025-07-22 | [A hand-merged Cargo.lock blocked a release](2025-07-22-cargo-lock-merge.md) | a lock-file merge conflict | ADR 0020 |
| 2025-11-17 | [Snapshot rebuilds stalled behind a migration](2025-11-17-snapshot-rebuild-stalled.md) | a slow snapshot query | ADR 0018, runbook database.md |
| 2025-12-09 | [files-svc's storage certificate expired](2025-12-09-files-certificate-expiry.md) | an upstream's certificate | ADR 0017, runbook upstreams.md |

Writing one: within five working days of the incident, by whoever led it. Times are UTC and real
time, not business time. Name services and routes; never name a tenant's credentials, and say
"a tenant" unless the tenant agreed to be named. Numbers that matter (how long, how many) are
stated; guesses are marked as guesses.
