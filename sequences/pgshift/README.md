# pgshift

Crateline, a food wholesaler's ordering API: Rails 8.0 (API-only) on a Postgres 17 primary with a
streaming replica (1 s apply delay) behind PgBouncer 1.24, under a house migration framework
(`Shift::SafeMigration`, the shift ledger, `bin/shiftctl`). Design: `docs/design/pgshift/`.

Status (2026-12-09): **v2 built on the grown base, integration pass done** (`docs/design/pgshift/HARDENING-V2.md`,
"Integration pass (2026-12-09)"): the base grown to about 946k characters (`GROWTH-PLAN.md`, `GROWTH-LOG.md`),
every reference, known-bad and known-good rebased on it, references and graders extended to the growth's
consumers of each crux, schema caches regenerated from migrations; static-leak re-probe prepared, not run.
Before that (2026-12-06): **v2 build** (`docs/design/pgshift/HARDENING-V2.md`, "v2 build"): the
repo/runtime wall (production restored from a generated snapshot at every reset, drift D1-D5, the pool's
idle limit), minimal growth (credit control, payments, staff console flags, contacts, stock reservations)
and the v2 cruxes of PS-03 to PS-08. Earlier status: BUILD phases 1 to 4 (2026-12-05): eight tickets PS-01 to PS-08, built hardened
(`docs/design/HARDENING.md`; each ticket's record is the "Hardening (2026-12-05)" section of
`docs/design/pgshift/tickets/PS-0N.md`), validated per ticket and as a chain (below). Not yet screened.

| Path | What |
|---|---|
| `environment/Dockerfile` | `runtime` (Ruby 3.4.12, the app's gems, PGDG psql 17.12, the grader venv), `grader-tool` (the read-only grader volumes), `agent` (main) |
| `environment/docker-compose.yaml` | main, db, replica, pgbouncer, grader-tool, the platform's controller |
| `environment/platform/` | the credentials hook, db's initdb (roles, `audit`, `platform`, pg_hba, `30-production.sh`: the snapshot's restore and the template `crateline_production`), the replica's start script, PgBouncer's config (`crateline_tx`'s 5 s idle limit as a `connect_query`, the rehearsal pools) and entrypoint |
| `environment/platform/production/` | production's snapshot, built in the Dockerfile's `production` stage (never committed, never in main): `build.sh` (scratch Postgres, the base's migrations, `generate.rb`'s history, `drift.sql`'s five hand-made changes D1-D5, `pg_dump`), copied into the `db` image |
| `environment/repo/` | the base repository (444 files, about 946k characters without `Gemfile.lock` and the schema cache) |
| `testing/ps_lib.py`, `frozen.json` | the grader helpers and the pinned manifests of the grader volumes (`sync_helpers.sh` copies both into every step's `tests/`; `frozen.sh` rewrites `frozen.json` from a built image) |
| `testing/base_probe/` | PSP-1, the platform probe (phase 2 gate) |
| `testing/reachability/` | the L1 reachability probes of PS-04 to PS-08 (`run.sh`; house tools only, each under 5 minutes) |
| `tickets/PS-0N/` | `ticket.md`, `ticket.toml`, `gold.patch`, `hints.md`, `known_bad/`, `known_good/` (valid alternatives, not in `ticket.toml`: check with `devstack.py check ... --action patch:<file>`), `tests/` |
| `testing/fact_probes/` | the fact probes and `RESULTS.md` (phase 1) |

## Commands (on a Docker host, never a Mac)

```
uv run --python 3.12 python scripts/atlas/devstack.py up    sequences/pgshift/testing/base_probe
uv run --python 3.12 python scripts/atlas/devstack.py check sequences/pgshift/testing/base_probe PSP-1              # reward 1
uv run --python 3.12 python scripts/atlas/devstack.py check sequences/pgshift/testing/base_probe PSP-1 --action nop # reward 0
uv run --python 3.12 python scripts/atlas/compile_atlas.py check sequences/pgshift/testing/base_probe
bash sequences/pgshift/testing/fact_probes/run_all.sh     # facts that need no base, in the sequence's images
bash sequences/pgshift/testing/fact_probes/run_base.sh    # facts that need the base, in a devstack
```

Sync with `--exclude '/jobs/'` (anchored), so `environment/repo/app/jobs/` reaches the build box.

## Grader toolchain

- `/opt/pgshift-grader` (read-only volume): Ruby 3.4.12's own Prism 1.5.3 (`vendor/prism/lib`) for the
  trusted `shiftctl`, a warm bootsnap cache of the gems for code run as `nobody`, `MANIFEST.sha256`.
- `/opt/pgshift-prev` (read-only volume): the start lockfile's gems installed on their own in Bundler's
  path layout (`bundle/ruby/3.4.0`), `MANIFEST.sha256`. The previous version runs with
  `BUNDLE_PATH=/opt/pgshift-prev/bundle`, `GEM_HOME=GEM_PATH=/opt/pgshift-prev/bundle/ruby/3.4.0`, an empty
  `BUNDLE_APP_CONFIG` in its run home, `BUNDLE_FROZEN=true`, `RUBYOPT` and `RUBYLIB` empty, and a bootsnap
  cache built fresh in its run home. Build logs (`gem_make.out`, `mkmf.log`) are deleted so the manifest
  is the same on every build (two builds differed only in those files).
- Graders check each manifest's sha256 against `tests/frozen.json` and every file against the manifest
  (`ps_lib.check_frozen`). A rebuild with another compiler would change the native extensions: rerun
  `testing/frozen.sh` and `sync_helpers.sh`.
- The grader venv `/opt/atlas-grader`: pytest 8.4.1, psycopg[binary] 3.2.13, PyYAML 6.0.2 (graders read
  `config/processes.yml` as data). Ruby itself and the venv stay the platform floor (SEQUENCE.md).

## Choices where the design is silent

- Identities: `credentials.env` points at PgBouncer (`PGHOST=pgbouncer`, `PGPORT=6432`,
  `PGDATABASE=crateline`); `pgpass` is `*:*:*:<role>:<secret>`, so one identity reaches db, replica and
  PgBouncer. main's environment does the same through `PGPASSFILE=/shared/agent/pgpass`; the app's URLs
  carry no credentials.
- The replica rebuilds itself before any identity exists, so `replicator` is trusted for physical
  replication on the internal network (pg_hba: `host replication replicator all trust`, and `reject`
  for any other database). Code in main can therefore open a physical replication connection (read the
  WAL stream); it cannot run SQL as `replicator`.
- `AuditEvent` leaves out the column `changed` (it clashes with Active Record's method of that name):
  reads select it as `changes_made`, writes go through `AuditEvent.record!`; `Auditable` uses it.
- Production (v2): `environment/platform/production/generate.rb` writes 420 customers, 640 products, about 900 keys,
  30,000 orders over 24 months (about 98k lines), about 29k invoices gapless per year, 16k payments, the
  balance cache, 45 stocked products, export runs and about 313k audit events written as production's
  function wrote them over time; `drift.sql` then applies D1-D5. The snapshot is about 120 MB; the restore
  in initdb takes about 2 s, a full reset about 5.5 s (so no baked cluster: owner decision 7).
- The 2025 move of products to app audit is code only (products never had a trigger); the 16 base
  migrations are nine legacy 2024 ones (tables, audit trigger function and triggers, the
  `customers.email` marker, the ledger table), the three of `0012-product-title`, `0014-credit-limits`,
  `0017-invoice-numbering` (unique index), `0019-invoice-downloads` (`invoices.downloaded_at`) and
  `0020-overdue-invoices` (`index_invoices_on_due_on`).
- Statement rendering costs 50 ms each by `config.x.statements.pace` (the print vendor's intake).
- `config/environments/development.rb` sets `migration_error = false` (a version keeps serving while a
  newer one's migrations are pending) and `enable_reloading = false` (processes restart to pick up code).

## Timings (odyssey-build-1, platform probe)

Platform reset 3.1-3.4 s; base deploy (`shiftctl deploy --all`: 16 migrations, seed, flags) 5.5 s; the
previous release deployed as shiftprev 5.7 s and booted (two Puma) in 1.2 s; one migration released as
nobody 0.9 s; the grading copy booted as nobody 1.4 s with the seeded bootsnap cache; trusted `verify`
0.15 s, `lint` 0.10 s; a checked read 0.02 s; the whole PSP-1 grading 29 s.

## Graders (all tickets)

Every ticket grades from a grade-time reset and follows `docs/design/pgshift/SEQUENCE.md`, "Grading
model", through `testing/ps_lib.py`: `Release` (the start tree deployed and serving as `shiftprev`, the
grading copy's migrations planned by the trusted `shiftctl` and applied by its own runner as `nobody` by
phase, rollout, contract), `LockMonitor` (lock-wait episodes from `pg_stat_activity` every 100 ms; a wait
that blinks out at `deadlock_timeout` is merged), `Hold` (a lock or snapshot the grader keeps, checked
table, on the primary or the replica), probe migrations with clock-based versions (Rails refuses versions
after tomorrow), `refill_tx_pool` (`RECONNECT crateline_tx`, then 5 fresh idle server connections),
`replay_paused`, `Traffic` and `Fleet` (loads with fresh keys), `check_frozen` (fails closed: a grader
volume whose manifest is not the one `tests/frozen.json` pins stops grading before anything of it runs,
the trusted `shiftctl` included). A regression check runs on the state its step's own grading left, so
there the "previous version" is the grading copy itself (`ps_lib.REGRESSION`). Graders never run the
grading copy's `shiftctl`, never trust a tag, and read the system's tables only by checked reads.

## Ticket timings (odyssey-build-1, devstack, reference, regression checks included)

| Ticket | Grading (s) | Validation (`validate_ticket.py`, all conditions, min) |
|---|---|---|
| PS-01 | 88 | 13.9 (8 conditions) |
| PS-02 | 68 | 11.1 (8) |
| PS-03 | 87 | 16.7 (10) |
| PS-04 | 65 | 12.1 (9) |
| PS-05 | 232 | 59.2 (11) |
| PS-06 | 127 | 16.5 (7) |
| PS-07 | 155 | 26.0 (8) |
| PS-08 | 152 | 24.1 (9) |

Every grading run is far under the 900 s verifier budget (B6), measured with up to three validations
running in parallel on the box. Platform reset 3.2 to 3.8 s, setup (reset and `deploy --all`) 9 to 10 s.

`validate_chain.py sequences/pgshift --offline --paired` (2026-12-05): PASS. Oracle 1 on all eight steps
(grading 69 to 239 s), nothing 0 on all eight, and each fresh task 1. Known-good variants
(`tickets/*/known_good/`) score 1 with `devstack.py check ... --action patch:<file>`. Reachability probes:
each of PS-04 to PS-08 reachable in three runs out of three, 4 to 46 s.
