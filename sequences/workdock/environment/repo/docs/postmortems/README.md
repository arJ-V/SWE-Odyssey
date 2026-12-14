# Postmortems

Written reviews of incidents people noticed, one file each, newest last. How to write one and run the
review: `docs/runbooks/incident-review.md`. Reviews name roles, never people or customers.

| Date | Incident | Cause, in a line | What changed |
|---|---|---|---|
| 2026-04-18 | [Nobody could reach Workdock from outside: the certificate expired](2026-04-expired-tls-certificate.md) | a manual yearly renewal; every check ran inside the network | automatic renewal (platform); on-call checks from outside |
| 2026-06-08 | [A help-desk relay's retries made hundreds of tasks and slowed every workspace](2026-06-webhook-retry-storm.md) | blind retries of a non-idempotent command; one token could hold every connection | ADR 0014; on-call's "Runaway integrations" |
| 2026-07-21 | [Task changes hung during a release](2026-07-migration-lock-timeout.md) | a migration's foreign key waited behind a `psql` session left in a transaction | `lock_timeout` for strong locks; on-call's lock queries |
| 2026-09-15 | ["React to comment" vanished for members and guests](2026-09-mistyped-manifest-permission.md) | a copied manifest entry kept the wrong (but real) permission | `x-permission` read in review against the extension's README |
| 2026-10-13 | [The board's comment counts refetched themselves into an outage](2026-10-cache-stampede.md) | one query per card, and a poll that invalidated the whole family | ADR 0016; counts per project; polls only while visible |

Two reviews with the same cause mean the first one's actions did not reach it: check this table when
you write a new one.
