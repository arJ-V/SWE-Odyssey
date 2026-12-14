# relaybox platform fact probes: results

Run 2026-12-05 on `odyssey-build-2` (Ubuntu 24.04, Docker 29.1), in relaybox's own environment
brought up with `scripts/atlas/devstack.py up sequences/relaybox/testing/base_probe` (the probe
sequence shares `sequences/relaybox/environment/`): `postgres:16.4-alpine` and
`nats:2.10.29-alpine` at the digests of `environment/docker-compose.yaml`, Go 1.22.12, psycopg
3.2.3 and nats-py 2.9.0 from the grader venv. Each probe ran in `main` as the grader
(`devstack.py sh --verifier`), with the agent's identity read from `/shared/agent/`:

```
bash sequences/relaybox/testing/fact_probes/run_all.sh          # all, or: run_all.sh P4 P8
```

Every fact holds; no fallback was needed.

| Fact | Holds | Observed |
|---|---|---|
| P1 `FOR UPDATE` placement | yes | `FOR UPDATE [SKIP LOCKED]` with a window function (in a subquery or at the same level), an aggregate with `GROUP BY`, `DISTINCT` and `UNION`: each rejected, SQLSTATE 0A000 ("FOR UPDATE is not allowed with window functions", "... with GROUP BY clause", "... with DISTINCT clause", "... with UNION/INTERSECT/EXCEPT"). A per-tenant `CROSS JOIN LATERAL (... ORDER BY id LIMIT g.n FOR UPDATE OF d SKIP LOCKED)` over `unnest(tenants, limits)`, the LIMIT taken from the outer row as `internal/dispatch/claim.go` does: allowed, 5 rows for limits 2, 2, 1. |
| P2 `SKIP LOCKED` | yes | With 3 of 5 rows locked by an open transaction, `FOR UPDATE SKIP LOCKED` returned the other 2 in 1 ms; a plain `FOR UPDATE` waited until the 2 s statement timeout cancelled it (57014). |
| P3 enum values | yes | `ALTER TYPE delivery_state ADD VALUE 'skipped'` inside a transaction block: allowed; using the value in that transaction: 55P04 "unsafe use of new value "skipped" of enum type delivery_state"; after a commit the value can be used. |
| P4 `now()` | yes | Inside one transaction `now()` stayed at its start (two reads 0.3 s apart were equal) and was the host's clock (2026-12-05); the platform clock read 2026-03-02T09:00:00Z, 277 days away; `platform.clock_advance` moved the platform clock and left `now()` at host time. |
| P5 core NATS | yes | Two plain subscribers got 10 of 10 messages each; a two-member queue group split them 6 + 4; the message published before anyone subscribed was not delivered. |
| P6 work-queue consumers | yes | On a work-queue stream with a consumer filtered on `probe.p6.<tag>.>`, a second consumer filtered on `probe.p6.<tag>.t1` was rejected: 10100 "filtered consumer not unique on workqueue stream". |
| P7 header names | yes | Go 1.22.12: `req.Header.Set("x-acme-env", ...)` stores the key `X-Acme-Env`, and the server reads `X-Acme-Env`. |
| P8 the platform clock | yes | `platform.sim_clock` has one row, owned by `platform` (NOLOGIN, not a superuser). UPDATE, INSERT, DELETE and TRUNCATE are refused (42501) for both `builder` and `verifier`; no login role but the superuser (reachable only over the db container's socket) has a write privilege. `clock_advance(interval '-1 second')` is refused (22023, "the platform clock only moves forward"). The builder advanced it by 1 s and a `LISTEN relay_clock` session received `2026-03-02T09:00:02.000000Z`; the verifier advanced it too. The builder cannot replace, alter or drop `clock_advance`, `SET ROLE platform`, take the table's ownership or create objects in schema `platform` (42501). Found and fixed while confirming (2026-12-05): `NOTIFY relay_clock` is not authenticated, and `pkg/clock` used to take the payload for the time, so a builder's forged notification moved the system's business time to 2030 without touching the table; `pkg/clock` now only re-reads the table on a notification (the platform probe RBP-1 checks it, `test_forged_clock_notification_is_ignored`). |

P1 to P3 and P5 to P7 confirm `docs/design/relaybox/PROBES.md` on the pinned images. P4 and P8
are about the clock that `environment/platform/initdb/10-clock.sql` builds, and were probed against
it. P8's "writable by nobody" holds literally because the verifier is not a superuser (it reads
everything through `pg_read_all_data` and writes schema `relay` through default privileges).

## Rerun on the v2 walled base (2026-12-06, odyssey-build-2)

P1 to P8 hold again on the walled base (production restored at reset). New:

| ID | Fact | Result | Observed |
|---|---|---|---|
| P9 | A JetStream file store copied into the server's store directory before it starts is recovered with its streams, messages and consumer state | holds | After a reset: streams DELIVER and LEGACY; LEGACY 57 messages, first `evt-bridge-q-01`; consumer `legacy-fanout` 57 pending, 0 unacknowledged, delivered up to 0; DELIVER empty with consumer `workers`. Needs LEGACY without `max_age` (24 h of real time would expire the copied messages); the fallback (LEGACY empty, the 57 only as unfanned rows) is not needed |
