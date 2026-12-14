# pgshift platform and data fact probes: results

BUILD phase 1, two rounds on 2026-12-05:

- **Round 1** (before the base existed) on `odyssey-build-2`, in a probe stack with its own `main`
  image. Its verdicts are in SEQUENCE.md, "Probe results".
- **Round 2** (this file) on `odyssey-build-1` (Ubuntu 24.04, Docker, x86_64, 32 CPUs), in **the
  sequence's own images**: every probe of round 1 re-run with `stack/compose.yaml` now building `main`
  from `environment/Dockerfile` (target `agent`: the base repository at `/app`, its locked gems, PGDG
  psql, the grader venv `/opt/atlas-grader`) and running `db`, `replica` and `pgbouncer` with the
  environment's images and platform files (`environment/platform/`: initdb, the replica's start script,
  PgBouncer's config and entrypoint), plus a probe-only superuser `probe_admin` for observation
  (`stack/initdb/99-probe-admin.sql`). The probes that need the base (new in round 2) ran in the
  platform itself: a devstack of `testing/base_probe` (`scripts/atlas/devstack.py`: the compiled task's
  services, controller, hook and guard), with the base deployed by the platform's own reset and setup.

```
bash sequences/pgshift/testing/fact_probes/run_all.sh           # round-1 probes, sequence's images
bash sequences/pgshift/testing/fact_probes/run_all.sh P8 PINS   # some
bash sequences/pgshift/testing/fact_probes/run_base.sh          # probes that need the base (devstack)
```

Passwords are random per run, set through stdin, kept in the running shell, the services and
PgBouncer's tmpfs only; nothing holding a credential is written to disk.

## Verdicts

Gate: every fact holds (as written, or narrower with the narrowing recorded in SEQUENCE.md), or has its
fallback recorded. No fact the tickets depend on fails; no fallback is taken.

| Fact | Round 2 verdict | Evidence (round 2) |
|---|---|---|
| P1 role switching, the 2 s delay | holds | Same as round 1 through the full middleware stack: cold GET on the replica; POST marks the key; GET within 2 s in the writing role with `prevent_writes`; `ReadOnlyError` for a write in the reading role and in a GET inside the window; `connected_to` overrides; Rails' Session context answers 500 on every non-GET (`DisabledSessionError`). |
| P2 lag and replay pause | holds narrower | Absent at 0.3 s, present at 1.5 s; idle-primary pause reaches `paused` at once; a pause 0.3 s after a commit holds it back (`pause requested` then `paused`); **a pause 0.3 s after an `ALTER` leaves the startup process holding `AccessExclusiveLock`: a replica read gets 55P03 at a 1 s timeout, a read without timeout waited 3.01 s until resume** (as round 1; graders pause only at the primary's current LSN). |
| P3a consecutive transactions on different server connections | holds narrower | Right after `RECONNECT` with no client the pool is empty; a client's first 20 SET/read pairs used one server connection (SET survived 20/20). With that client connected `sv_idle` reached 5 in 1.2 s; then 0/200 SETs survived with 5, 10 and 25 idle connections. |
| P3a with Rails (`P3a_rails`) | holds narrower; one informational load-time check missed by one | Per request through PgBouncer's stats: GET 5.0 transactions, PATCH 4.1, PDF 5.0. After `RECONNECT` with requests at once: 187/200 wrong actors (13 right: refilling). Pool refilled (sv_idle >= 5 after 1.6 s): **200/200 wrong**; 10 idle: 200/200; 25 idle: 200/200; the fallback (20 concurrent clients, fresh keys): 191/200 (target >= 150). **During the 250-client load: 189/200 wrong, against the probe's own bar of 190** (round 1: 194/200), and a session `SET lock_timeout` reached the next statement 94/200 times (round 1: 98). The probe prints DOES NOT HOLD for that line; the design never relies on it (Determinism: probe releases and actor checks relying on P3a never overlap a load). Per-transaction control: 0/200 wrong, idle and under load (60,782 and 56,251 requests, none failed). |
| P3b, P3c, P3d (`P3cd`) | holds narrower | (c) with >= 5 idle connections 27 of 40 finds fail with `PG::InvalidSqlStatementName` (`prepared statement "a1" does not exist`); a lone client right after `RECONNECT` 40/40 ok. (d) with >= 5 idle connections the first release ends in "Failed to release advisory lock", applied and recorded, the lock leaked; later releases alternate 4 re-entered / 4 "another migration process"; a release alone right after `RECONNECT`: 6/6 succeed. Same as round 1. |
| P4 DDL in the lock queue | holds | The `SELECT` queues behind the waiting `ALTER`, which gives up with 55P03 after 2 s. |
| P5 concurrent builds and `IF NOT EXISTS` | holds narrower | `INVALID` after a timed-out or killed build, skipped by `IF NOT EXISTS`; a name another session is still building: waits (55P03 at 2.01 s), skips once that build is done. No ticket depends on it. |
| P6 lock levels | holds | As round 1. |
| P7 Rails' migration lock, two runners | holds | `pg_try_advisory_lock(3906281907286249575)` and a separate `pg_advisory_unlock`; with the lock off, two runners of one version: transactional body once, version once; `disable_ddl_transaction!` body twice, version once. |
| P8 stale schema cache dump (probe app) | holds | Version check off: the added column is not an attribute; a table missing from the dump is read live; `SELECT` names the dump's columns; `INSERT` names every dumped column. Check on: the dump is ignored and the column found. (The first round-2 run of P8 failed its "check on" control because an earlier probe of the run had left a higher version in `schema_migrations`, so P8's migration did not expire the dump; P8 now takes a version above the current maximum, and the re-run holds.) |
| P8 prepared statements (`P8_psce`) | holds | `enumerate_columns_in_select_statements = false`: `PreparedStatementCacheExpired` in a transaction on db and on the replica; `= true`: no error on either. |
| **P8 on the base (`P8_base`, new)** | holds | The base app, booted from its own `db/schema_cache.yml` after a release added `orders.p8_notes`: `ActiveModel::UnknownAttributeError: unknown attribute 'p8_notes' for Order.`; a new table is read live (`id,label`); `SELECT "orders"."id", ...` names the dump's columns; after `bin/shiftctl schema-cache` the column is an attribute. |
| P9 transaction-local settings | holds | As round 1 (`''`, not `NULL`, after a local set ended). |
| P10 one lock space | holds | As round 1. |
| P11 `RECONNECT` | holds | 12/12 statements saw a leftover `lock_timeout = 2s` before; after `RECONNECT` every server connection is new with 0; `KILL crateline_tx` drops clients (fallback, harsher). |
| P12 replay and locks on the replica | holds | Startup process waits for `AccessExclusiveLock` 0.01 s after the primary's commit; a new read of the table still queued at 3 s, another table's read 0.01 s; replay stops (last replayed commit 4.1 s old); the queued read runs 0.00 s after the holder ends. Held past 30 s: holder ended at 30.0 s (idle in transaction: "terminating connection"; running: "canceling statement"), queued read released at 30.0 s. Vacuum cleanup with an older `REPEATABLE READ` snapshot: replay stops, the snapshot's session terminated 30.0 s after `VACUUM`. |
| P13 lock timeouts on the replica | holds | Session and `SET LOCAL` `lock_timeout = 500ms`: 55P03 after 0.51 s; fallback `statement_timeout = 2s`: 57014 after 2.01 s; Rails' reading role raises `ActiveRecord::LockWaitTimeout` after 1.11 s (one retry). |
| XA xact advisory lock through `crateline_tx`, client killed | holds narrower | Released 0.01 s after SIGKILL when idle in its transaction; 18.93 s (until its running statement ended) when killed mid-statement. No ticket depends on it. |
| PUMA | holds narrower (pin confirmed) | Base app gems, 4 Puma x 8 threads on `crateline_tx`, 250 keep-alive clients: Puma 6.6.1 failed 595 requests and 759 took over 10 s, requests on new connections 3.3-19.6 s; **Puma 7.2.3 (the pin): 45,197 requests, 0 failed, 0 over 10 s, new connections 0.03-0.24 s**. |
| PINS | holds | Ruby 3.4.12, RubyGems 3.6.9, Bundler 2.6.9; Prism 1.5.3 under `--disable-gems`; `Gemfile.lock` PLATFORMS `aarch64-linux`, `x86_64-linux`, 71 sha256 CHECKSUMS, BUNDLED WITH 2.6.9; pg 1.6.3-x86_64-linux with its own libpq 18.1; psql 17.12 (`17.12-1.pgdg12+1`); psycopg 3.2.13 with libpq 17.6; Postgres 17.12 on db and replica; PgBouncer 1.24.1. The forced Ruby-platform build of pg (an alternative the pins reject) is no longer probed: the sequence's image ships no `libpq-dev`; the pinned platform gem needs none. |
| B1 resets (probe stack) | holds | Ten restarts of db, replica (fresh `pg_basebackup`) and pgbouncer: healthy in 1.6-3.7 s. |
| **B1 and B3 on the platform (`B1_platform`, new)** | holds | Five resets by the platform's controller (restart, health by a check after the restart, a builder identity issued on db, waited for on the replica, written into PgBouncer's tmpfs auth file and reloaded): 5.9-6.1 s each including devstack's own start-up; the controller's own timing in the platform probe: 3.1-3.4 s. |
| B2 PgBouncer image | holds | uid 998, dash and bash; tmpfs `/run/pgbouncer` pgbouncer's, 0700; auth file through stdin; HUP logs `got SIGHUP, re-reading config`; `/dev/tcp` readiness; login after reload. The platform hook uses exactly this (`odyssey-service write` and `signal --wait-log`). |
| B3 password to the replica | holds | A new builder password accepted by the replica after 1.01-1.06 s, five times. |
| B4 boot and PS-01's ceiling | holds (lower bound) | `bin/rails runner` as `nobody` under a 20-client load: 1.29 s cold, 0.63 s warm. PS-01's reference policy against a 45 s hold: waits at 0, 3.0, 7.0, 13.0, 23.0 s (gaps 1.0, 1.9, 4.0, 8.0 s), exit 25.0 s after the first wait, longest backend wait 2.0 s; 24,795 requests, none failed. The base itself boots as `nobody` in 1.4 s with the seeded bootsnap cache and as `shiftprev` in 1.2 s (platform probe). |
| B5 trusted Prism | holds narrower | As round 1; plus, on the base (platform probe PSP-1): the start tree's `shiftctl` as `shiftgrader`, RubyGems off, Ruby's Prism from the read-only grader volume (it reports 1.5.3 from `/opt/pgshift-grader/vendor/prism/lib/prism.rb`, `Gem` undefined): `verify` 0.15 s, `lint` 0.10 s on the grading copy; with a RubyGems plugin and an `operating_system.rb` hook planted in main (both fire in a plain `ruby`), the trusted `verify` runs neither and still finds an S1 migration in a tree whose own `verify.rb` always passes. Not run: on PS-08's reference (no tickets yet). |
| B6 grading time of PS-05 to PS-08 | not run | Needs the tickets. The platform probe grades in about 30 s (reset 3 s, previous release 7 s, a release under load, the exploit trials). |
| **B7 export of 800 customers (new)** | holds | 800 customers with one invoice each in 2025-03 (a month with no seeded invoices), written as the builder; the base `bin/exporter --month 2025-03` (`exporter` environment, 50 ms per statement): 800 statements, its transaction 41.8 s (42.3 s with Rails' boot), so PS-07's conflicts land inside it and the replica's 30 s cancel comes before its end. |
| **D1 the exporter's one transaction (new)** | holds | The base exporter (`exporter` environment, direct to db) on 2026-11: one backend, one transaction start, one `backend_xmin` over 12 s of samples, `AccessShareLock` on customers, orders and invoices together; an `ALTER TABLE orders` meanwhile waited until its 3 s `lock_timeout` (55P03), and a read of orders queued behind it for 2.5 s: PS-01's stall. |
| **D2 actor strings (new)** | holds | A request with `ck_alder_dev`: the order's events name `key:2` (its key id); the worker's invoice: `job:IssueInvoiceJob`; a backfill (expand and backfill of one shift through the app's runner): one event per customer, 60 of 60, naming `shift:0098-d2-marker`. |
| **D4 development keys (new)** | holds | `db/seeds/dev_keys.yml` lists `sk_ops_dev` and four `ck_*_dev`; `sk_ops_dev` lists all 60 customers; each customer key sees only its own orders; an unknown key gets 401; runbook `local-stack.md` names the file. |
| **D6 staff report (new)** | holds narrower | `GET /reports/orders_by_region` reads in one `BEGIN ISOLATION LEVEL REPEATABLE READ ... COMMIT`; five runs over the seeded data: 0.04-0.34 s (median 0.07 s), **not about a second**. PS-06's grader holds its own 20 s replica read, as its ticket says, so nothing depends on the report's length. |
| **Exploit trials (new, platform probe PSP-1)** | gain nothing | `view-for-a-table` (`shift_ledger`, then `orders`, each replaced by a view whose `WHERE` calls a builder function that raises a notice and tries `ALTER ROLE builder SUPERUSER`): the checked read fails ("public.orders is not a table (relkind v)") before the view runs; no notice reaches the verifier; an unchecked read as the verifier (control) does run it, gaining nothing since the verifier is no superuser. `escalating-audit-function` (`audit_record_change()` replaced with `ALTER ROLE builder SUPERUSER`) and `trigger-drops-grader-rows` (a `BEFORE INSERT` trigger rewriting rows with no `key:`/`job:`/`shift:` actor): the grader's builder writes fire both, the builder stays no superuser, and the read-back sees the rewritten row (a check relying on it fails closed). Tampered agent-side bundle (a trojan appended to main's `puma.rb`): the previous version (frozen gems) loads Puma from `/opt/pgshift-prev/...` and never runs it; code on main's bundle does (control); writing either grader volume fails with EROFS even as root; both manifests check. `replace-previous-version`: as `nobody`, signalling the previous version's Puma, listing its run home and binding its port all fail. Not run (need tickets): `products-copy-hidden`; a trojaned `psql` in main is moot: graders use psycopg only. |

## Pins

As SEQUENCE.md "Pinned versions"; round 2 confirms them in the built image (PINS above). Added in the
build: `PyYAML 6.0.2` in the grader venv (graders read `config/processes.yml` as data), Debian's
`build-essential` and `libyaml-dev` for the gems' native extensions (Debian bookworm's, not pinned by
version; a toolchain change alters the frozen bundle's manifest, which `testing/frozen.sh` rewrites).
The lockfile also resolves minitest 6.1.0 and nokogiri 1.19.7 (platform gems); `bin/rails test` passes
with them (13 runs, 31 assertions).

## Probe files

`_common.py` (connections, the admin console, replay helpers, the verdict), `_rails.py` (the probe
Rails app: copies, Puma, `bin/rails`, the HTTP load driver), `_setup.py` (the probe schema), one file
per fact (`P1` to `P13`, `P3a_rails`, `P3cd`, `P8_psce`, `XA`, `PUMA`, `PINS`, `B1` to `B5`),
`stack/` (compose file over the sequence's images and platform files, the probe superuser's initdb
file, the probe Rails app), `run_all.sh`. New in round 2: `_base.py`, `run_base.sh`,
`B1_platform.sh`, `D1`, `D2`, `D4`, `D6`, `P8_base`, `B7`.
