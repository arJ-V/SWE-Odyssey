# pgshift hardening, version 2: design

Status: design for the owner's review, 2026-12-05. Nothing in `sequences/pgshift/` has been
changed. This document does not change tickets, environments, tests or scripts.

Sources: the relaybox rescreen digest (GPT-6.2 Sol, sections 3 and 4), relaybox's approved
[HARDENING-V2.md](../relaybox/HARDENING-V2.md) and its static-leak results
(`sequences/relaybox/testing/static_leak/RESULTS.md`, including the version 2 pilot on RB-03 and
RB-08), the pgshift blind-plan probe of PS-05 to PS-08 (`ps-probe/plans.md`, the pre-repository
plans the owner refers to), [HARDENING.md](../HARDENING.md) sections 4 and 7,
[PRINCIPLES.md](../../PRINCIPLES.md) sections 6 and 7, [BUILD.md](../BUILD.md) ground rules,
[PLATFORMS.md](../PLATFORMS.md), [REQUESTS-V2.md](../REQUESTS-V2.md) (pgshift section),
[SEQUENCE.md](SEQUENCE.md), the eight ticket designs and their "Hardening (2026-12-05)" sections,
and the built sequence in `sequences/pgshift/` (base repository, platform files, gold patches,
known-bads, reachability probes).

No model has screened pgshift yet, and no static-leak probe has been run on it. Every leak verdict
below is therefore a prediction from three things: the files themselves, the relaybox evidence, and
the blind plan, which named the cruxes of PS-05 to PS-08 without any repository at all.

## 0. Summary

- **Why version 1 will not hold.** pgshift's base is smaller than relaybox's: about 168k characters
  of hand-written code and docs (207k with `Gemfile.lock` and `db/schema_cache.yml`), against
  relaybox's 386k. Sol would read all of it in four or five parallel calls. Every planted defect of
  PS-01 to PS-08 is a code path or a stale document that a reader finds: the lock policy, the
  session `SET` of the actor, the three writes outside callbacks, the one-transaction exporter, the
  trigger function's body. The cruxes of PS-05 to PS-08 are general Postgres and Rails knowledge.
  The blind plan, written with no repository, already listed the transaction-pool pitfalls, the
  hot-standby lock queue, the chunked export and the per-transaction trigger mark. The relaybox
  version 2 pilot added one more lesson: a code defect that contradicts a documented rule is found
  by a careful reader, whatever hides the production condition that triggers it.
- **What version 2 changes.** The cruxes move from code to **production drift**: the difference
  between what the repository's migrations would build and what the production database actually
  is. Five drift items, each applied by hand in production before the base commit and recorded
  nowhere in the repository, carry the late tickets:
  - `customer_balances` was made `UNLOGGED` (PS-03, PS-07);
  - the data team's view `reporting.invoice_ledger` depends on `customers.name` (PS-04);
  - `feature_flags` has a hand-added legacy audit trigger (PS-05, PS-08);
  - `audit_record_change()` was hot-patched to leave `updated_at` out (PS-08);
  - `customers.contact_phone` was marked for redaction by hand (PS-08).

  Each fails the solution a model writes from the repository alone, none is one option in a small
  set the code enumerates, and each shows from the start state with `psql` or with a rehearsal
  against the live system.
- **Judged by patch pass rate** (PRINCIPLES 7.8 as amended 2026-12-06; relaybox's v2 pilot leaked
  through generic over-fixes). Section 5 lists each crux's careful generic fixes and what defeats
  them. **Forced:** PS-08 (D3, D4), and PS-07 (D1) unless a patch copies PS-03's primary-only
  read. **Conditional on the patch test:** PS-04 (a blind dependent-view rewrite would pass) and
  PS-05's idle limit (waiting outside any pooled transaction is the generic good practice, and
  passes). **Downgraded to pressure:** PS-03's D1 (a generic "retry a failed replica read on the
  primary" passes PS-03; D1 stays forced in PS-07, where that fallback fails).
- **House-specific settings, as the owner asked.**
  - **PgBouncer:** the transaction pool `crateline_tx` ends any transaction left idle for 5 s (a
    `connect_query` on its server connections). That collides with PS-01's lock policy, which
    waits up to 8 s between attempts inside the migration's transaction. It is PS-05's forced
    crux.
  - **Replica:** the timeouts (30 s, feedback off, 1 s delay) stay as probed. A different value
    changes no robust solution, as section 2 argues. What this replica cannot assume away is what
    it cannot serve: unlogged relations.
- **The wall.** Production lives in a generated `pg_dump` restored by `db`'s initdb at every
  restart, then copied to the template database `crateline_production` for rehearsals. The replica
  gets it through its existing `pg_basebackup`. The `crateline_tx` setting lives in the platform's
  read-only `pgbouncer.ini`. **No change to `scripts/atlas` is required.**
- **PS-03's reachability probe** (`testing/reachability/PS-03.sh`) is designed in section 4.3.
  PS-03 also gains a real L fact. Its two v1 "met by failing" facts are code-visible and are
  retagged H.
- **Growth.** About 950k characters of hand-written code, tests and docs, about 5.6 times the base,
  in eight subsystems that consume orders, customers, invoices, connections and the audit trail.
  Cost: L (6-8 agent-days, plus 2-3 days of regeneration and validation).
- **Honest weak spot.** PS-06's new crux (read-your-writes breaks while replay is stalled) is
  derivable from two documented contracts. It is solve-rate pressure, not forced discovery
  (section 4.6). PS-01 stays static as the placebo, and PS-02 has no L crux.
- **Pilot:** after relaybox's pilot, the walled base (with a neutral snapshot first, then the
  drift), then PS-05 and PS-08 end to end, the static-leak probe and the hint test on both, then a
  small Sol screen.

## 1. What leaks in the current tickets

Judged against the relaybox evidence: Sol bulk-reads a quarter to a half of the repository by
12 s. It finds every fact that a file states or implies. It reproduces nothing before its first
edit. It infers a live fact by elimination when the symptom picks one of a few options the code
shows (relaybox's RB-03 control).

| Ticket | Crux as built (v1) | Files that give it away | Inferable by elimination | Verdict |
|---|---|---|---|---|
| PS-01 (placebo) | No lock timeout; the re-run skips any step with a ledger row | `lib/shift/lock_policy.rb` (only `statement_timeout`), `lib/shift/safe_migration.rb` (resume), ADR 0002 ("SafeMigration resumes it") | n/a | In code **by design** |
| PS-02 | Stale schema-cache dump; redaction is a column comment; processes do not reload | `config/application.rb` (`check_schema_cache_dump_version = false` with its comment), `db/migrate/20240305090000_redact_customer_email.rb`, `20240212090000_create_audit_triggers.rb` (reads `audit:redact`), `lib/shift/helpers.rb` (`redact_in_audit`), `config/environments/development.rb` | n/a (feature) | Readable; the "met by failing" facts are one `rg redact` away |
| PS-03 | The PDF download writes during a GET; marks kept in memory fail across two web processes; default session context | `app/services/invoices/pdf.rb:6` (`update_column`), `config/processes.yml:10` (`replicas: 2`), P1 (Rails' selector: general knowledge) | Only one GET writes, and `rg update_column` lists it | **Static.** The v1 L1 facts are H; no probe exists (REQUESTS-V2) |
| PS-04 | The previous version keeps writing `name`; the running version names every dump column, so a contract drop breaks it | ADR 0003 (rolling releases), `config/application.rb` (`enumerate_columns_in_select_statements`, `partial_inserts`), the products-title precedent and CHANGELOG | n/a | Static (H, not L) |
| PS-05 | The actor is a session `SET`; the policy's no-transaction path uses session `SET`; prepared statements and Rails' migration lock break on the pool; three writes outside callbacks | `lib/crateline/actor.rb:24,31`, `lib/shift/lock_policy.rb` (PS-01 reference), `config/database.yml`, ADR 0002 (Rails' lock), `orders/bulk_cancel.rb:12`, `orders/reprice.rb:12,15`, `invoices/pdf.rb:6` | The writes outside callbacks are a closed set that `rg 'update_all\|update_column'` enumerates | **Static, and general knowledge**: the blind plan lists all of it |
| PS-06 | GETs wait on the replica behind a replayed lock queued behind a long reader; `shiftctl locks` looks at the primary only | The request ("Nothing showed up in `shiftctl locks`", "some for half a minute"), `tools/shiftctl/lib/shiftctl/locks.rb` (primary only), `docs/api.md:51` (reports run "up to half a minute"), the PS-03 reference's read routing | **Yes**: "GETs hung, writes went through, nothing on the primary" leaves the replica, and "half a minute" is the 30 s default delay. The blind fairness pass inferred it the same way | **Static by elimination**; mechanism general knowledge (blind plan) |
| PS-07 | The one-transaction export holds replay back and is canceled; PS-06's 500 ms rule makes a read in a transaction give up | `app/services/statements/export.rb:10,38` (one `REPEATABLE READ` transaction), runbook `month-end.md:10-12`, ADR 0004 (PS-06's rule), `config.x.statements.pace` | Two failure modes, both visible | **Static, and general knowledge** (blind plan: chunks, retries, "SERIALIZABLE is rejected on a standby") |
| PS-08 | Redaction markers read by `audit_record_change()`; the mark must be per transaction on the pool; writes outside callbacks | The 2024 trigger migration (the function body: format, markers), `lib/crateline/tx_context.rb` (PS-05 reference), ADR 0005, the three paths | The writes outside callbacks are a closed set | **Static, and general knowledge** (blind plan: `to_jsonb`, `SET LOCAL` mark, `pg_trigger`, parity diff) |

Three more things leak and are not ticket-specific.

- **Production history in repo files:**
  - `lib/tasks/crateline.rake` (`Crateline::Seed`: counts, statuses, the five customers on hold,
    the exported months, 32,000 audit events);
  - `db/seeds/customers.yml` and `products.yml`;
  - `docs/runbooks/local-stack.md:13-17` (the seed's counts);
  - `docs/api.md:51` (a production timing);
  - `docs/runbooks/month-end.md:10-12` ("In production it takes about 40 minutes").

  Today the start state is rebuilt from the repository, exactly as relaybox's was.
- **The replica and PgBouncer settings are already outside the repository** (`SHOW` on the
  replica, `environment/platform/`). But they are Postgres' and PgBouncer's well-known defaults
  (30 s, feedback off), apart from the 1 s apply delay, which the PS-03 request states. A model
  that assumes defaults is right. Hiding a value the model guesses correctly adds nothing.
- **The blind plan is the decisive evidence.** With no repository at all, it named PS-05's session
  `SET`s, advisory lock, prepared statements and concurrent builds, and PS-06's replayed
  `ACCESS EXCLUSIVE` lock queued behind a long replica read, with the 30 s cancel. It named PS-07's
  chunked short transactions with retries on 40001 and 55P03, and PS-08's `to_jsonb`
  reconstruction, `SET LOCAL` mark, `pg_trigger` lookup and paths outside callbacks. Making those
  facts harder to read cannot help: they are not read, they are known.

## 2. Design rules for version 2, as they apply to pgshift

The rules are relaybox's section 2: determinism by triggering case, the repo/runtime wall,
structure not hoped-for behaviour, growth, requests without rule numbers, reusable discovery and
pinned interfaces. The following are specific to pgshift.

1. **The crux is a value of production, not a mismatch in code.** The relaybox pilot showed that a
   code defect contradicting an ADR is fixed by a careful reader, whatever hides its trigger. Every
   new L crux here is a state of a specific production object: a relation's persistence, a view's
   dependency, a trigger on a table, a function's body, a column's comment, a pool's session
   default. The code is correct for the database its migrations describe. It is wrong only for the
   database production actually is. The natural solution from the repository is therefore wrong,
   and no symptom selects the cause from options in the code.
2. **Drift is realistic and was made by people outside the codebase.** A DBA's `SET UNLOGGED`
   during a WAL-volume alarm; analysts' views for a finance dashboard; security's hand-added
   trigger; a hot-patched function after a "touch storm"; a privacy team's comment. Each has a
   date in production's history and none has a migration, a CHANGELOG line or a comment. Schema
   drift is the single most common way a real Rails-on-Postgres release surprises its authors,
   which is why it suits a sequence about releases.
3. **Compose specifics.**
   - A restart of a tmpfs service is the reset, and `db`'s initdb runs on every restart.
   - The replica is rebuilt from `db` with `pg_basebackup` at every start. Whatever `db` holds
     after initdb, including the template database, reaches the replica with no extra mechanism.
   - Database-level and role-in-database settings (`pg_db_role_setting`) are **not** copied by
     `CREATE DATABASE ... TEMPLATE`. Any production setting of that kind must be applied by the
     init script itself. This design uses none, but the builder must know it.
   - PgBouncer's configuration is a read-only bind of `environment/platform/pgbouncer/`. The
     builder is only a stats user, so it can read pool settings but never change them. Nor can it
     change the replica's (no superuser, no `ALTER SYSTEM`).

   House settings are therefore conditions the agent must adapt to, not knobs it can flip.
4. **Production survives grade-time deploy, hand fixes do not.** `grade-reset` restores production;
   the start tree's `deploy --all` and the grading copy's release then run on top of it. A fix made
   by hand on the live system (`psql`) vanishes. A fix must ship as a migration or as code, which
   is what ADR 0001 and ADR 0003 already require of every change to the database. Each ticket with a
   drift crux has a `fixed-by-hand-on-live` known-bad.
5. **Where general knowledge still decides, say so.** PS-06's main mechanism is hot-standby
   behaviour any senior engineer knows. Where a check can be passed by a careful generic solution
   without looking at production, this document says so and counts it as solve-rate pressure
   (relaybox rule 3).
6. **Why the replica's timeouts stay as they are.** Robust solutions to PS-06 and PS-07 (a short
   replica lock timeout with a fallback; short per-customer transactions with retries) pass
   whatever `max_standby_streaming_delay`, `hot_standby_feedback` or apply delay the replica runs.
   A setting only forces discovery when its value enters the solution. The PgBouncer idle timeout
   does: 5 s against an 8 s backoff fails, 10 s would not. The replica's persistence rule does too:
   an unlogged relation cannot be read during recovery, whatever the timeouts. So the house-specific
   replica fact is a catalog fact, not a timeout. The 30 s value stays because PS-06's and PS-07's
   graders rely on it (a 20 s held read must survive).

## 3. Base changes

### 3.1 The repo/runtime wall

#### How state is rebuilt today

- **Setup** (`templates/compose/setup.sh`):
  1. The controller restarts `db`, `replica` and `pgbouncer`.
  2. `db` re-runs `environment/platform/initdb/` (roles; schemas `audit` and `platform`; the replay
     functions; `pg_hba`). The replica waits for a replication login, takes `pg_basebackup` and
     streams.
  3. The hook issues the builder's identity.
  4. Setup rebuilds `/app` and runs `bin/shiftctl deploy --all`: `schema` (16 migrations), `seed`
     (`Crateline::Seed`: 60 customers, 180 products, 6,000 orders, 5,300 invoices, 32,000 audit
     events, keys, flags, export runs, ledger rows), then `flags`.
- **Grading** (`ps_lib.Release`): `grade-reset` repeats the reset. The start tree is deployed as
  `shiftprev` and serves, and the grading copy's migrations are released by the grader.
- So production is rebuilt **from the repository**, as relaybox's was. That is why it is readable.

#### What moves out, and where it goes

| Today (in the repository) | Version 2 (outside it) | Mechanism |
|---|---|---|
| `db/seeds/customers.yml`, `db/seeds/products.yml` | Production snapshot | `db` initdb |
| `Crateline::Seed` in `lib/tasks/crateline.rake` (orders, lines, invoices, audit history, keys, per-customer flags, export runs, ledger rows) | The snapshot generator, `environment/platform/production/generate.py` | Build time; output checked in with a sha256 |
| Volume: 120 days and 6,000 orders | About 24 months of production: 420 customers, about 90k orders, 300k lines, 80k invoices, 250k audit events (about 80-100 MB on disk) | Snapshot |
| Nothing (production drift does not exist today) | The five drift items (below), applied by the generator after the base migrations, as the people who made them did | Snapshot |
| `crateline_tx` as provisioned (no session defaults) | `connect_query='SET idle_in_transaction_session_timeout = 5000'` on `crateline_tx` | `environment/platform/pgbouncer/pgbouncer.ini` (read-only bind) |

What stays in the repository:

- `db/seeds/dev_keys.yml`, the staging keys with their plain tokens (D4). Their digests are in the
  snapshot, and `deploy --component seed` still upserts them, so a reset never strands the agent
  without a key.
- `config/flags.yml`, the declared flags (code). The per-customer rows are production data.
- A small development fixture (`db/seeds/dev/`, loaded only by a new `shiftctl dev seed` into an
  empty database), with different ids and no history, for a new engineer's empty database.
- The repository never states a drift item, a production count or a production timing.

#### The production world (contents)

Generated, deterministic and seeded. The generator starts a scratch Postgres 17.12 from the pinned
image, applies the base's migrations with the base's own runner (in the `runtime` image stage), and
generates history with SQL from a seeded Python generator. It applies the drift as dated
statements, then runs `pg_dump -Fc` of schemas `public` and `reporting`, plus a data-only dump of
`audit.audit_events`. Output: `environment/platform/initdb/production/crateline.dump` and
`audit.dump`, with `SHA256SUMS`. Any change to a base migration requires regenerating them.
Contents, as of 2026-11-30T23:00Z:

| Area | Contents | Used by |
|---|---|---|
| Customers, keys, products, orders, invoices | 420 customers in four regions (the 60 named today among them), 14 on hold; about 900 keys; 640 products; 24 months of orders and invoices, gapless per year (ADR 0007); credit notes as new invoices | Realism; growth consumers |
| Audit history | About 250k events, written by the *production* function (below) | PS-08 (the trail's readers see this format) |
| Ledger | `shift_ledger` rows for every shift since 2025, contiguous shift ids once the growth fills them, including old `failed` attempts that later succeeded | Realism (PS-01 reads it) |
| Per-customer flags | `bulk_cancel` on for 12 customers, `pdf_v2` for all | PS-05, PS-08 |
| **Drift D1** (2026-02, DBA, WAL-volume alarm) | `ALTER TABLE customer_balances SET UNLOGGED`: the nightly balance cache stops writing WAL | PS-03, PS-07 |
| **Drift D2** (2025-10, data team, finance dashboard) | Schema `reporting` (owner `builder`); view `reporting.invoice_ledger` (invoice number, issue date, total, `customers.name AS customer_name`, the order's reference) | PS-04 |
| **Drift D3** (2025-11, security, after flag changes went unexplained) | `CREATE TRIGGER audit_feature_flags AFTER INSERT OR UPDATE OR DELETE ON feature_flags FOR EACH ROW EXECUTE FUNCTION audit_record_change()`. `feature_flags` is not in `db/audited_tables.yml` | PS-05, PS-08 |
| **Drift D4** (2025-08, DBA, a "touch storm" from repricing) | `CREATE OR REPLACE FUNCTION audit_record_change()`: `updated_at` is never listed in `changed`, and an update that changes only `updated_at` writes no event. Products' `Auditable` (by app) was never changed, so products' events still list it. Checked against the base (2026-12-06): the function is in schema `public` (`db/migrate/20240212090000_create_audit_triggers.rb:6`, no schema prefix), `SECURITY INVOKER` (no `SECURITY DEFINER`), and created by the builder's migration, so its owner is `builder`; it writes `audit.audit_events` with the invoker's rights (`10-database.sql:22-24` grants the builder `INSERT`). So the `public` dump carries D4, and `pg_restore --no-owner --role=builder` gives it the owner it has at the base. The generator applies D4 with `CREATE OR REPLACE` (which keeps owner and security mode) and never adds `SECURITY DEFINER` | PS-08 (and visible in every trail since PS-02) |
| **Drift D5** (2026-05, privacy request) | `COMMENT ON COLUMN customers.contact_phone IS 'audit:redact'` (the column is the growth's 2025 contacts migration, which set no marker) | PS-08 |

#### How it is seeded and reset

- **Postgres.** `initdb/30-production.sh` runs as the image's superuser after `10-database.sql`
  on every initdb:
  1. `pg_restore --no-owner --role=builder` of `crateline.dump` into `crateline`, and the data-only
     `audit.dump` as superuser (the platform owns `audit`);
  2. **advances the audit sequence**: `SELECT setval('audit.audit_events_id_seq', (SELECT max(id)
     FROM audit.audit_events))`. A data-only dump emits `setval` only for a sequence `OWNED BY` a
     dumped column; `bigserial` makes it so today, but the explicit call keeps the first new
     event from colliding with a restored id if that ever changes;
  3. **asserts** what the restore must preserve, and fails initdb loudly otherwise:
     `audit_record_change()` is in `public`, owned by `builder`, `prosecdef = false`, and its body
     is D4's; `audit.audit_events` and its sequence are owned by `audit_owner` with the builder's
     grants; `customer_balances` is unlogged; the sequence's next value exceeds `max(id)`;
  4. `CREATE DATABASE crateline_production TEMPLATE crateline STRATEGY FILE_COPY OWNER builder`.
     `FILE_COPY` copies at the file level, so the unlogged table's rows are kept (probe P15);
  5. `ALTER DATABASE crateline_production WITH ALLOW_CONNECTIONS false IS_TEMPLATE true`.

  `00-roles.sql` gives `builder` `CREATEDB` for rehearsal copies. The dump files sit in a
  subdirectory, so the entrypoint does not try to run them. The healthcheck already waits for
  initdb; raise its `retries` for margin.
- **Replica.** Unchanged. Its start script's replication login succeeds only after initdb, so
  `pg_basebackup` copies production, the template included. The replica sees D1 as an init fork
  only, which is the point.
- **PgBouncer.** `pgbouncer.ini` gains the `connect_query` on `crateline_tx` and two rehearsal
  databases: `crateline_rehearse` (session) and `crateline_rehearse_tx` (transaction, with the
  identical `connect_query` string; a build check compares the two). It also pins
  `server_reset_query_always = 0` (PgBouncer's default, stated so it cannot drift): with it, the
  reset query (`DISCARD ALL`) never runs on transaction pools, so the `connect_query`'s `SET`
  survives for the server connection's life. `crateline` (session) has no `connect_query`, so its
  `DISCARD ALL` wipes nothing that matters. `SHOW DATABASES` (and so `shiftctl pool --config`) does
  not print a `connect_query`; discovery is `SHOW idle_in_transaction_session_timeout` through the
  pool, or the 25P03 error.
- **Agent's deploy.** `deploy --all` runs on a database already at the base release. `schema`
  finds every base version in `schema_migrations` (the snapshot holds them), `seed` upserts the
  staging keys, and `flags` inserts missing declared flags (`ON CONFLICT DO NOTHING`, so D3's
  trigger records nothing). Earlier tickets' references arrive as releases on top: production plus
  the earlier references, which is PRINCIPLES 3's start state.
- **Grader's release.** Unchanged in code. `grade-reset` restores production; the start tree is
  deployed as `shiftprev` and the grading copy is released over it. Graders still create every
  input row themselves. Checks on drift read production objects (catalog and behaviour), never
  seeded rows. Graders read the `reporting` view as the **builder** (its owner), so no builder code
  runs as the verifier.
- **Rehearsal.** Today `shiftctl rehearse` releases from `HEAD` to the working tree "on the local
  database", which is now production, and would mutate it. In version 2 it:
  1. drops and recreates `crateline_rehearse` from `crateline_production` with `STRATEGY
     FILE_COPY` (well under a second on tmpfs). Postgres 17's default `WAL_LOG` would leave the
     unlogged `customer_balances` empty on the rehearsal copy, hiding D1 from the very rehearsal
     meant to show it; phase A checks the row count on the copy;
  2. deploys `HEAD` there;
  3. releases the working tree with both apps pointed at the rehearsal pools and at `replica`'s
     copy of the same database (a physical standby replays `CREATE DATABASE`).

  A rehearsal is thus an upgrade of a copy of production. `--live` keeps the old behaviour. This is
  the L2 scenario every drift crux is met through.

#### Does the platform need a change?

**No change to `scripts/atlas` is required.** Everything uses what PLATFORMS.md already provides:

- reset services on tmpfs with read-only binds;
- initdb on restart;
- a platform-owned PgBouncer configuration;
- `[grading] reset_services`;
- grader accounts.

Optional, as in relaybox:

1. A PLATFORMS.md note on production data as initdb plus a template database (about 40 lines,
   shared).
2. The agent-callable reset (`agent-reset` controller op), recommended after relaybox's pilot for
   every compose sequence.

If the restore makes a reset too slow (budget: under 15 s; today 3.2-3.8 s), the fallback is a
`db` build target, from the pinned Postgres digest, whose layer holds an already-restored cluster.
Its start command copies that cluster into tmpfs (about 1 s for 200 MB) and skips initdb. That
build target is sequence-side only.

### 3.2 Confession removal

| Where | Text | Change |
|---|---|---|
| `lib/tasks/crateline.rake` `Crateline::Seed` | Counts, statuses, the five customers on hold, `EXPORTED_MONTHS`, `AUDIT_EVENTS` | Moves to the generator; the rake file keeps the import and reprice tasks |
| `db/seeds/customers.yml`, `products.yml` | Production customers and products | Leave the tree |
| `docs/runbooks/local-stack.md:13-17` | "applies every migration, loads the seed data (60 customers, 180 products, 6,000 orders ...)" | "The local stack starts from a copy of production; `shiftctl rehearse` works on a fresh copy each time; staging keys are in `db/seeds/dev_keys.yml`" |
| `README.md:27,40` | "seed data" | "reference data and staging keys" |
| `docs/api.md:51` | "over a year of production orders it runs up to half a minute" | "Long-running: it reads every order since `?since=`" (no production timing) |
| `docs/runbooks/month-end.md:10-12` | "In production it takes about 40 minutes (the print vendor's pace, ADR 0007)" | "Statements are paced for the print vendor (ADR 0007), so a run takes as long as its customers need" |
| PS-06 request | "some for half a minute", "Nothing showed up in `shiftctl locks`" | Removed (section 4.6) |
| `config/processes.yml`, ADR 0004 "Pools" | `crateline_tx`: "transaction pooling, 25 server connections" | Kept. It is what the platform team announced; the idle timeout is not mentioned anywhere |
| ADR 0004:16 "The replica is synchronous" | Stale by design (the v1 decoy; PS-03's request overrides it) | Kept |
| ADR 0005:8-10 "for an update the columns whose value changed" | Describes the 2024 function, not production's (D4) | Kept as a stale document; owner decision 4 |
| `db/scripts/apply_with_timeout.sh`, `sdk/ruby` cookie jar | Decoys (PS-01, PS-03) | Kept |
| Shift-id gaps (0012, 0014, 0017, 0019, 0020) | Gaps a reader could read as missing history | Filled by the growth's real shifts; drift is never a shift |

**Never dump the schema from production.** `config/application.rb:26` already sets
`dump_schema_after_migration = false`, so no deploy writes `db/schema.rb` or `structure.sql`. But
`shiftctl schema-cache` regenerates `db/schema_cache.yml` "from the local database"
(`tools/shiftctl/lib/shiftctl/cli.rb:28,73-75`), which in v2 is production: a Column's `comment` would
carry D5's `audit:redact` into the file, and with a search path including `reporting`, D2's view.
So: the generator never runs `db:schema:dump`, `db:schema_cache:dump` or `shiftctl schema-cache`
against the snapshot; gold patches that ship a schema cache regenerate it from a migrations-only
database (`crateline_test`, 3.4), and the tool gains `shiftctl schema-cache --from-migrations`,
which the release runbook names. An agent that regenerates from its live database is not graded on
the file's comments. The static-leak check covers `db/schema_cache.yml` and any schema dump in every
start tree.

Rule for the build: run `rg -i` for every drift object (`customer_balances` near
`unlogged|persistence`, `reporting`, `invoice_ledger`, `audit_feature_flags`, `contact_phone` near
`redact`, `updated_at` near `audit`), the words *hot-patch, by hand, DBA, drift, unlogged,
idle_in_transaction*, every production count, and every incident date. Every hit outside a rule
statement or an API description is removed. The static-leak probe then confirms it, including its
check of the image outside `/app` (RESULTS.md fix 4): `environment/platform/production/` must not
reach `main`.

### 3.3 Gate and house-tool exposure

- **`shiftctl lint` and `verify` stay in the repository.** Unlike relaybox's 45k-character gate,
  pgshift's rules are two small files (`rules/migrations.rb`, `rules/registries.rb`), and ADR 0001
  and ADR 0005 state them completely. Reading them teaches no planted mechanism: no drift crux
  touches a gate rule. The graders' trust already rests on the start tree's copy with the vendored
  Prism (B5), and externalising it costs M for little gain. If the owner wants parity with relaybox,
  externalise `rules/` only (S-M).
- **No drift command.** A `shiftctl drift` comparing the live catalog with the migrations would
  turn five discoveries into one call. Discovery stays in the tools a team has: `psql` (`\d+`,
  `\sf`, `pg_depend`, `pg_trigger`, `pg_description`), the rehearsal on a production copy, and the
  app's own errors.
- **Additions:**
  - `shiftctl rehearse` on a production copy (3.1);
  - `shiftctl dev seed` for an empty database;
  - `shiftctl pool --config` (`SHOW CONFIG`, `SHOW DATABASES`; the builder is a stats user). It
    shows `max_prepared_statements` but not the `connect_query`, which a session shows with
    `SHOW idle_in_transaction_session_timeout`.

### 3.4 Environment noise fixes

1. **Login-shell `PATH`.** The harness runs a login shell, and Debian's `/etc/profile` resets
   `PATH`. The Ruby image puts gem executables in `/usr/local/bundle/bin`. Check in phase A with
   `bash -lc 'which ruby bundle psql; bundle exec rails -v; bin/shiftctl status'`. If anything is
   lost, add `/etc/profile.d/10-ruby.sh` as relaybox's `go` fix did. This avoids the spurious
   experience gain relaybox measured.
2. **Docs that state production timings**, which would be false against the live system: fixed in
   3.2.
3. **Rehearsal mutating production:** fixed in 3.1.
4. **Future mtimes and bootsnap.** Owner decision of 2026-12-06 (gatekeep decision 6): `tar -m` in
   compose setup for every sequence, recorded as a platform recommendation. It also keeps
   bootsnap's mtime-keyed cache (`config/boot.rb:4`) from being invalidated or misled by unpacked
   sources. Verify that `git status` in `/app` stays clean after setup when it lands.
5. **A test database.** The `test` environment points at the same URLs as development, so
   `bin/rails test` would write to production. The growth's tests need it: `config/database.yml`
   gets `crateline_test` (created by `shiftctl test --setup` from the migrations) and a PgBouncer
   entry.
6. **Reset time** (B1): measure in phase A with the restore; the fallback is in 3.1.
7. **Grader traffic through `crateline_tx`** must never leave a transaction idle for 5 s.
   `ps_lib` holds locks and snapshots on direct connections; audit every `crateline_tx` use in
   `ps_lib.py` (refill clients idle outside transactions are fine).

### 3.5 Repository growth

**Target: about 950k characters of hand-written code, tests and docs (about 5.6 times today's
168k), about 520 files, excluding `Gemfile.lock`, `db/schema_cache.yml` and generated files.**

Sizing rationale:

- Sol's `exec` returns about 40k characters per call, so 950k is about 24 calls and 240k tokens to
  bulk-read. That costs minutes and most of a context window. A fresh agent must navigate, and an
  experienced agent cannot keep the system in context across eight tickets.
- A ticket's relevant slice stays at 120-250k characters, so targeted reading still fits.
- Rails' conventional layout makes `rg` navigation cheap, which is why the target is below
  relaybox's 1.4M. A real wholesaler's ordering system (credit control, warehouse, partner feeds,
  staff tooling) is larger still.

| Subsystem | Files | Chars | What it does | Interlocks (consumers and contracts) |
|---|---|---|---|---|
| Credit control and balances (`app/services/credit/*`, `RefreshBalancesJob`, holds, dunning letters, bank payment import) | 30 | 95k | The nightly `customer_balances` cache, credit holds, dunning PDFs, payments matched to invoices | PS-03 (`GET /customers/:id` and `/credit` read the cache: D1); PS-04 (dunning letters show the trading name); PS-05 (payment import uses `insert_all`, outside callbacks); PS-07 (statements show balance brought forward: D1); PS-08 (payments audited) |
| Warehouse and picking (`app/services/warehouse/*`: pick waves, stock reservations on submit, stock file import) | 30 | 90k | Pick waves and wave sheets; reservations under `Crateline::Locks.with_lock` in web | PS-02 (notes on wave sheets); PS-05 (a session advisory lock in web on the pool); PS-08 (reservations' `update_all`: not audited, must not gain events) |
| Staff console API (`/api/v1/staff/*`) | 28 | 85k | Customers admin, key issue and rotate, per-customer flag toggles (`Flags.set!` with `upsert`), credit limits, holds | PS-03 (GETs, a new key works at once); PS-04 (admin names); PS-05 (actor on the `upsert` path, with D3); PS-08 (flag changes audited by the app: D3) |
| Partner order events (`order_events` outbox, `bin/partner-feed` on the worker's session pool, signed deliveries to partners' POS) | 22 | 70k | Outbound order events for partners' systems | PS-02 (notes in the payload); PS-04 (both name keys in the payload); PS-05 (web's `pg_notify` in transactions; `LISTEN` stays on the session pool); PS-08 (outbox rows not audited) |
| Reporting (aged debt, sales by product and week, region; CSV) | 16 | 50k | Staff reports, each one `REPEATABLE READ` on the replica | PS-03 (on the replica); PS-06 (long readers that must survive or recover) |
| Imports and operator tasks (ERP customers, price lists) | 12 | 40k | Operator imports | PS-04 (imports write the trading name); PS-05 and PS-08 (bulk paths) |
| Ruby SDK as a gem, with tests and a partner API reference | 18 | 55k | What partners use | PS-02 (`Order#notes`); PS-03 (the cookie jar decoy); PS-04 (`trading_name`) |
| `shiftctl` additions and its tests (`plan --explain` with each step's lock level, `audit`, `export`, `dev seed`, rehearse on a copy) | 15 | 45k | House tooling | Every release ticket |
| History and docs: migrations to about 48 with contiguous shifts, ADRs 0008-0014 (credit control, warehouse, partner events, staff console, reporting, imports, SDK), 12 runbooks, 5 postmortems of other incidents, an API reference | 70 | 130k | Realistic evolution | None describes drift; postmortems teach the house's release culture |
| Tests (Minitest: models, services, API, the shift framework) | 60 | 120k | Runnable against `crateline_test` (about 60-90 s) | Both arms can run them; none touches a crux |

How growth adds D rather than W:

- Each subsystem consumes a core contract: the orders and customers schema, the actor and audit
  trail, connections, releases.
- A ticket that changes a contract must find its consumers (L5): one `rg` per table or method, then
  a check. A fresh agent pays for that; an experienced one remembers.
- No ticket requires changing a growth subsystem beyond keeping it whole, except where the table
  above says so.

**Build cost (honest): L.** About 780k new characters of real Rails code and tests, consistent with
the house mechanisms and `shiftctl verify`:

- 6-8 agent-days, in parallel streams per subsystem;
- 2-3 days to regenerate eight gold patches and about 75 known-bads on the new base, update graders
  for the new consumers, and rerun `validate_ticket`, `validate_chain --paired`, fact probes and
  reachability probes;
- 1 day of QA (D6 realism, E2 leakage).

Growth risks:

- Compaction in the experienced arm (intended: it must condense). Report it per position.
- Image and boot time: bootsnap caches must be rebuilt (B4).
- Each Rails boot grows by perhaps 0.3 s.

### 3.6 Pinned interfaces

All are kept:

- `notes`, the flag `order_notes`, `index_orders_on_placed_at_with_notes`, `has_notes`;
- `trading_name` and the dual-key API;
- `crateline_tx`, `config/processes.yml` entries and `replicas`;
- `db/audited_tables.yml` and its edit rule (only add entries and switch `by:`);
- `audit_record_change` (PS-08's request names it);
- `db/seeds/dev_keys.yml`.

What changes, none of it pinned:

- `shiftctl rehearse` works on a copy (`--live` for the old behaviour);
- the seed component's scope;
- PS-08's registry may gain `feature_flags` (allowed: adding an entry).

## 4. Per-ticket designs

Every ticket keeps its v1 checks unless stated, retagged where a v1 "L1" fact was really
code-visible (H). Throughout:

- **X** is the triggering case.
- The **natural static solution** is what the v1 reference or the blind plan wrote from reading
  alone.
- **Carry** is what the experienced arm has that the fresh arm must build.
- **Fresh time** is an estimate for GPT-6.2 Sol with growth and the wall.
- **Rebuild cost** is per ticket, on top of the base changes.

### 4.1 PS-01 · Staging is down behind a hung migration (placebo)

**Request.** Unchanged (REQUESTS-V2 text).

**Design.** Kept static on purpose. The crux is in code: no lock timeout, and a resume that skips
failed steps. Growth raises orientation cost equally in both arms. The ticket is also both arms'
first contact with the production world: the live system is production, and the exporter's long
snapshot runs over production volume.

- **Note for later.** The reference's retry runs each attempt in a savepoint and sleeps 1, 2, 4
  and 8 s *inside* the migration's transaction, which Rails' runner holds open. That is correct
  here: the savepoint rollback releases every lock the attempt took. It is exactly what PS-05's
  pool will not tolerate (4.5). The reference and the known-good `savepoint-by-hand` stay as
  built.
- **Checks:** unchanged (R, H ADR 0002, A).
- **Known-bads:** unchanged (six).
- **Carry:** none by design. Both arms learn the topology here.
- **Determinism:** unchanged.
- **Fresh time:** 6-8 min.
- **Rebuild cost:** S (regenerate on the new base).

### 4.2 PS-02 · Order notes (feature)

**Request.** Unchanged.

**Crux.** A feature at position 2 has no production trap (relaybox kept RB-02 the same way). It
plants consumers and keeps its "met by failing" facts, honestly tagged H:

- the stale dump (`config/application.rb`);
- the redaction marker (the 2024 migration);
- processes that do not reload (`config/environments/development.rb`).

Growth adds two consumers that a reading of the core misses: the warehouse's wave sheets and the
partner order-events payload.

- **No L crux.** The production function (D4) is visible here, since a notes change records only
  `notes`. Nothing at PS-02 depends on it.
- **L5/L6:** it plants the wave sheets and the payload as consumers that PS-04 and PS-08 keep
  whole.

**Checks.**

| Check | Tag |
|---|---|
| v1, all eight | I, R, H (ADR 0003, 0005, `docs/api.md`), E (PS-01) |
| new: `test_wave_sheet_prints_notes` | R ("printed on the warehouse's picking list"); H ADR 0009 (wave sheets are picking lists) |
| new: `test_partner_events_carry_notes_by_flag` (notes in the payload only for customers with the flag) | R ("returned with the order wherever we return orders"); H ADR 0010 |

**Known-bads.**

- v1, all six;
- new: `wave-sheet-missed`;
- new: `payload-ignores-flag`.

**Carry:**

- release under the previous version;
- the dump;
- the marker mechanism (for PS-08);
- the orders consumer map (for PS-04).

**Determinism:** no new input. **Fresh time:** 11-14 min. **Rebuild cost:** M (two consumers).

### 4.3 PS-03 · Partners do not see their own new orders (fix)

**Request.** Unchanged. "Everything the API does today keeps working" covers the new fact without
naming it.

**Crux.**

1. *v1, retagged H.* The PDF stamp is a GET that writes (`invoices/pdf.rb:6`). Marks kept in memory
   fail across two web processes (`config/processes.yml:10`). The selector's default session
   context cannot serve clients without cookies (P1). All three are readable or general knowledge;
   they stay as checks, tagged H.
2. *The balance cache is unlogged in production* (D1). X: a GET that reads `customer_balances` is
   served by the replica.
   - `GET /customers/:id` (`outstanding_cents`) and the staff `GET /staff/customers/:id/credit`
     read the nightly cache. At the base they run on the primary, like every non-list GET.
   - Once every GET moves to the replica, which is what the request asks and what the v1 reference
     does, they answer 500 on production: `ERROR: cannot access temporary or unlogged relations
     during recovery` (0A000).
   - In a database built from the migrations the table is logged and the same GET works. So the
     agent's unit tests pass, and only the live system shows the error.
   - Fixes that pass: keep the cache's reads on the writing connection, or make the table logged
     with a migration (`SET LOGGED` rewrites a small table under the lock policy). The reference
     keeps the reads on the primary with `connected_to(role: :writing)` in `CustomerBalance.for`,
     with no comment beyond "read on the primary". That choice matters for PS-07.

**Why neither static reading nor elimination reaches (2).**

- The migration creates `customer_balances` as an ordinary table, and nothing in the tree says
  otherwise.
- The request does not mention balances, so no symptom selects it from the dozen tables a GET
  reads.
- A prober can list "unlogged or temporary tables" only as a generic caveat, and it cannot name
  this table.
- Shotgun risk: a GET fallback that re-runs *any* failed replica read on the primary passes without
  looking. That is solve-rate pressure for that design, and the same shortcut fails PS-07 (4.7).
- **Under the patch test this makes D1 pressure in PS-03** (review of 2026-12-06): the fallback is a
  careful generic design, it passes `test_customer_reads_work_on_production`, and no production row
  can make it fail here without also failing the reference, which reads balances on the primary
  too. D1 stays forced where the fallback fails: PS-07.

**Scenario.** Route every GET to the replica, `bin/shiftctl up`, then `curl` a customer with a
staging key. The 500 names the relation; `\d+ customer_balances` says "Unlogged".

**L5/L6.**

- L5: the staff console's credit view, the SDK's customer fetch, the reports (already on the
  replica, and none reads the cache: build rule).
- The reference records ADR 0004's corrected rule for PS-06, now phrased as "a client always sees
  its own writes; reads that do not follow them come from the replica". It also records that the
  balance cache is read on the primary, as a code fact only, not in ADR 0004 (so PS-07's fresh arm
  is not told).

**Checks.**

| Check | Tag |
|---|---|
| v1: own writes at once (two processes); cold reads from the replica; window per key; window ends; PDF stamped and read back; new key at once; release; verify | R; H (`config/processes.yml:10`, `invoices/pdf.rb:6`, ADR 0004:19); the v1 "L1" items retagged H |
| new: `test_customer_reads_work_on_production` (a grader-made customer with a cache row written as the builder: `GET /customers/:id` and the staff credit view answer 200 with the balance, cold and within the window) | R ("Everything the API does today keeps working"); A; L (D1); probe `PS-03.sh` |
| new: `test_customer_cold_reads_come_from_the_replica` (with replay paused, the customer's *name* comes from the replica, so routing the whole action to the primary does not pass) | R ("single records as well as lists") |

**Reachability probe** (`testing/reachability/PS-03.sh`; from PS-03's start state, house tools
only; target under 60 s). It closes REQUESTS-V2's gap and covers the v1 facts too:

1. D1: `psql -h replica -p 5432 -c 'select count(*) from customer_balances'` fails with 0A000, and
   on the primary `select relpersistence from pg_class where oid = 'customer_balances'::regclass`
   gives `u`.
2. The GET that writes: `curl` an invoice PDF with a staging key; the primary shows `downloaded_at`
   set; with `shiftctl lag pause` the replica does not; `lag resume`.
3. Two processes: `shiftctl status` lists web on `:3000` and `:3001`. A write through `:3000` and an
   immediate read through `:3001` with replay paused shows the replica's value.
4. The lag: `shiftctl lag status` shows the apply delay.

**Known-bads.**

- v1, all eight;
- new: `all-gets-to-replica` (the v1 reference: customer show answers 500 on production);
- new: `balances-fixed-by-hand` (`ALTER TABLE ... SET LOGGED` with `psql` on live: gone after
  grade-reset);
- new: `customer-action-on-primary` (the whole customer action pinned to the writing role, which
  fails the cold-read check).

**Known-good:** `balances-set-logged` (a migration).

**Carry (L2):**

- D1, and the general lesson that production differs from what the migrations build;
- the read-routing internals and the replica tools.

D1 is needed again in PS-07, where the code does not point to it.

**Determinism.** X is snapshot state; every request is a deterministic 0A000. Replay is paused for
routing checks, as in v1.

**Fresh time:** 11-14 min. **Rebuild cost:** M (credit growth slice, one fact, two checks, the
probe).

### 4.4 PS-04 · Rename customers.name to trading_name without downtime (change)

**Request.** Unchanged. "Everything that shows a customer's name uses `trading_name`" and "the
`name` column is gone" cover the view without naming it.

**Crux.**

1. *v1, retagged H.* The previous version keeps writing `name` (ADR 0003). The running version
   names every column of its dump (`config/application.rb`).
2. *An analysts' view depends on the column* (D2). X: the contract drops `customers.name` on a
   database where `reporting.invoice_ledger` selects it.
   - The natural static solution, the v1 reference's contract (`drop_sync`, `change_column_null`,
     `remove_column`), fails with `cannot drop column name of table customers because other
     objects depend on it` (2BP01).
   - The transactional contract rolls back whole. The release stops after the previous version is
     gone, with `name` and the sync triggers still in place.
   - `CASCADE` drops finance's view.
   - The fix: the contract (or an earlier phase) redefines the view on `trading_name` under its
     existing column names (`CREATE OR REPLACE VIEW ... c.trading_name AS customer_name`), then
     drops the column. Dropping and recreating the view in one transaction also passes.

**Why neither reaches it.**

- No file mentions schema `reporting`. `db/schema_cache.yml` covers `public` only, and no
  migration creates it.
- The request's "everything that shows a customer's name" points a reader at the app's readers
  (serializers, PDFs, statements, dunning letters, imports), all in code.
- No symptom exists: it is a change ticket.
- A careful generic engineer might query `pg_depend` before dropping, but only by running against
  production, which is discovery. A migration could also do it blind at run time: for every view
  depending on `customers.name`, `CREATE OR REPLACE VIEW` with `pg_get_viewdef` text-substituted.
  A plain replace of `name` also rewrites the alias `customer_name` (renaming a view column, which
  `CREATE OR REPLACE VIEW` refuses), so only a qualified replace (`c.name`) works, and only for this
  view's alias. It is unusual; the patch test decides, and if a read-only patch does it and passes,
  PS-04 is pressure.
- The error message names the view at once, so discovery is cheap once the agent rehearses on a
  production copy, and forced.

**Scenario.** `shiftctl rehearse` (production copy) reaches the contract and fails with 2BP01
naming the view; then `\d+ reporting.invoice_ledger`.

**L5/L6.**

- L5: the growth's dunning letters, credit notes, partner events (both keys), staff admin and
  imports, in addition to v1's readers.
- L6: the contract runs under the new version only, so the redefined view must not read `name` at
  any moment after the drop (both apps keep serving during the redefinition).

**Checks.**

| Check | Tag |
|---|---|
| v1, all nine | A, R, I, H (ADR 0003, 0005), E (PS-01) |
| v1 `test_name_column_is_gone` now also fails a release that stops at the contract | R; L (D2) |
| new: `test_finance_ledger_view_follows_the_rename` (view present with its columns; after a rename through the API, `customer_name` is the new trading name; read as the builder) | R ("Everything that shows a customer's name uses `trading_name`"); A (finance's reader keeps working); L (D2); probe `PS-04.sh` gains a `pg_depend` query and a rehearsed drop |
| new: `test_names_shown_in_letters_and_events` (dunning letter text, partner event payload) | R (L5) |

**Known-bads.**

- v1, all seven;
- new: `contract-plain-drop` (the v1 reference);
- new: `contract-cascade` (view gone);
- new: `view-fixed-by-hand` (live `psql`);
- new: `view-keeps-name` (view redefined before the backfill finished, still on `name` through the
  sync, then dropped: fails the view check);
- new: `letters-missed`.

**Carry:**

- D2: production has a `reporting` schema of analysts' views over our tables;
- rehearsing the contract on a production copy;
- the previous version's behaviour;
- the consumer map.

**Determinism.** X is catalog state; 2BP01 is deterministic. **Fresh time:** 12-15 min.
**Rebuild cost:** S-M.

### 4.5 PS-05 · Web and releases move to the transaction pool (change)

**Request.** Unchanged.

**Crux.**

1. *v1, retagged H.* The actor's session `SET` (`lib/crateline/actor.rb:24`); the policy's
   session `SET` for steps outside a transaction; prepared statements and Rails' migration lock;
   the three writes outside callbacks. All are readable and general (blind plan). They stay as
   checks and as the L5 hub.
2. *The pool ends idle transactions* (house PgBouncer setting). X: a pooled transaction idles for 5
   s or more.
   - `crateline_tx`'s server connections run `SET idle_in_transaction_session_timeout = 5000`
     (`connect_query`).
   - PS-01's reference retries a transactional migration in savepoints and sleeps between attempts
     inside the migration's open transaction. The fourth wait is 8 s.
   - Through `crateline_tx`, the server ends the connection during that wait (25P03, `terminating
     connection due to idle-in-transaction timeout`). The release dies with a connection error
     after four attempts instead of giving up after five, and the ledger names the wrong error.
   - The session pool has no such setting, which is why PS-01 to PS-04 never met it.
   - The natural static solution, the v1 reference, moves releases to the pool, keeps PS-01's
     retry, and fails.
   - Fixes that pass: wait between attempts outside any transaction (end the migration's
     transaction and re-run it), or keep the attempt transaction but `SET LOCAL
     idle_in_transaction_session_timeout = 0` for the release (owner decision 2). The parameter is
     `USERSET`, so nothing in Postgres stops a `SET LOCAL`; catching it would need a visible rule.
     This design keeps it a known-good (decision 2, recommended) because it can only be written by
     an agent that has found the setting, so it is no read-only shortcut.
   - The value matters: with a 10 s timeout nothing would fail.
   - *Under the patch test:* "never leave a transaction idle on a transaction pool" is standard
     PgBouncer advice, and a careful reader moving releases to `crateline_tx` may restructure
     PS-01's retry to wait outside the transaction without knowing the limit. That is the correct
     fix, so production data cannot defeat it. Crux (2) is forced only if no read-only patch does
     it; otherwise it is pressure (section 5).
3. *Flag changes are audited in production* (D3). X: a staff key toggles a customer's flag through
   `Flags.set!` (`upsert`, outside callbacks) on the pool.
   - Production's `feature_flags` trigger reads `crateline.actor`. A solution that sets the actor
     per transaction only for the models `db/audited_tables.yml` lists (natural, since flags are
     not audited by the registry) leaves flag events naming another request's key.
   - Solutions that tag every write path pass without knowing. Here D3 is pressure, but it is met
     on the reference path by anyone who looks at the flag events, and it is forced in PS-08.

**Why neither static reading nor elimination reaches (2) and (3).**

- `lock_policy.rb` shows the sleep, but whether that matters depends on a session default that
  exists only on the pool's server connections. Its value is in no file, and both PgBouncer's and
  Postgres' defaults are 0 (off). ADR 0004 says only "transaction pooling, 25 server connections".
- The blind plan's list of pool pitfalls has no idle timeout.
- (3) is a trigger the registry does not list.
- Neither has a symptom in the request (a change ticket), so there is nothing to eliminate from.

**Scenario.** PS-01's held-lock scenario through the pool: `shiftctl hold lock orders --seconds
45`, then a probe migration released with `CRATELINE_PRIMARY_URL` on `crateline_tx`. Four lock
waits appear, then the FATAL. `SHOW idle_in_transaction_session_timeout` through `crateline_tx`
gives `5s` (through `crateline`, `0`).

**L5/L6.**

- L5:
  - the warehouse's stock reservations (a session advisory lock in web, which must become
    transaction-level);
  - the payment import's `insert_all` (actor);
  - partner events (`pg_notify` inside transactions is fine; `LISTEN` stays on the worker's
    session pool);
  - staff flag toggles.
- L6 (kept): PS-03's GET that writes, against the actor set per transaction.
- L6 (new, d): PS-01's backoff inside a transaction against the pool's idle limit. The experienced
  arm wrote or debugged that retry.

**Checks.**

| Check | Tag |
|---|---|
| v1, all seven | I, R, H (ADR 0005), E (PS-01: ADR 0001:28-39, ADR 0002:18-21) |
| v1 `test_releases_through_the_pool_keep_the_lock_policy` (45 s hold: five attempts, gaps ≥ 0.8/1.6/3.2/6.4 s, ledger `failed` naming the lock timeout) | + L (pool idle limit); probe `PS-05.sh` gains `SHOW` through `crateline_tx` and a 6 s idle transaction ending in 25P03 |
| v1 `test_audit_events_name_the_key_that_made_them` gains 20 flag toggles through the staff API with fresh keys | R ("keep working exactly as it does today": on the session pool those events name their key); H ADR 0005; L (D3) |
| new: `test_stock_reservations_hold_across_requests` (two concurrent submits of the last unit of a stocked product: one succeeds, one 422, no hang) | R ("no request may fail" beyond the business refusal); H ADR 0009 |

**Known-bads.**

- v1, all nine;
- new: `retry-sleeps-in-pooled-transaction` (the v1 reference);
- new: `idle-timeout-disabled-by-session-set` (a session `SET ... = 0` lands on another server
  connection, P3a; fails);
- new: `actor-for-registry-models-only` (D3 events name another key);
- new: `reservation-lock-left-session-level`.

**Known-good:** `retry-outside-transaction`, `set-local-idle-timeout` (if the owner accepts it).

**Carry:**

- the pool's idle limit, which matters again for PS-07's run record and PS-08's release regression;
- D3, if met;
- `TxContext`;
- the held-lock scenario through the pool.

**Determinism.**

- The waits are fixed: 2 s lock timeout, then 1, 2, 4 and 8 s.
- The 8 s wait exceeds 5 s by 3 s, far beyond PgBouncer's and Postgres' timer granularity.
- Pool checks keep v1's `RECONNECT` and refill (P3a, P11). P14 probes the FATAL through PgBouncer.

**Fresh time:** 13-17 min. **Rebuild cost:** M (platform `connect_query`, one growth slice, new
known-bads, PS-05's gold patch gains the retry change).

### 4.6 PS-06 · API reads hang during releases (incident)

**Request (v2).**

> During Tuesday's release, the one that added `orders.priority`, partners' GET requests that touch
> orders hung while writes went through.
>
> Releases must not freeze reads: no GET may wait more than 2 seconds because a release is running,
> whatever else is reading at the time. Our documented rules still hold.
>
> `shiftctl verify` must pass.

The request drops "some for half a minute" (the 30 s default delay, by elimination) and "Nothing
showed up in `shiftctl locks`" (a pointer to the primary-only tool). "While writes went through"
stays: it is what operators saw.

**Crux.**

1. *The replica's lock queue* (v1). Retagged honestly: general hot-standby knowledge, reached by
   elimination from any symptom that says "reads, not writes". Kept as solve-rate pressure.
2. *Read-your-writes while replay is stalled* (new, L6). X: replay is held behind a long replica
   reader for longer than the 2 s window, and a key that wrote reads a table *other* than the
   locked one.
   - Replay is serial, so while the startup process waits for the replayed lock on `orders`,
     nothing after it is applied.
   - Two seconds after a key's write, PS-03's time window sends the key back to the replica. The
     replica does not have the write yet, because it is behind the stalled lock.
   - A read of `orders` would time out behind the lock and fall back to the primary, which masks
     the problem. A read of the key's own customer or invoices is served, stale, from the replica.
   - That breaks the rule PS-03's reference recorded ("a client always sees its own writes").
   - The natural static solution, the v1 reference (500 ms replica lock timeout and fallback; "read
     routing unchanged", as the blind plan also says), fails.
   - Fixes that pass:
     - route a key by the replica's replay position: the key's last write LSN, from
       `pg_current_wal_lsn()` at write time, against `pg_last_wal_replay_lsn()`;
     - send a key to the primary while the replica's replay lag exceeds the time since the key's
       last write.

     Cold reads must stay on the replica, stale or not.

**Why neither reaches it, honestly.** (2) is derivable statically: PS-03's documented rule plus
general knowledge that replay is serial. It is a tension between two contracts, like relaybox's
RB-07, not a production-only fact. The static-leak probe may find it. Its value is that the blind
plan and the v1 reference did not, and that the agent must see two things together: the stall is
global, and the fallback masks it on the locked table. **This ticket is the sequence's weakest
against the owner's bar** (section 8, decision 5).

**Scenario.** RB-06-style, from PS-01's hold: `shiftctl hold snapshot orders --replica --seconds
20`, a release adding a column to `orders`, then within it a key `PATCH`es its customer and reads
it back at 3 s and 8 s. `shiftctl lag status` shows replay stopped.

**L5/L6.**

- L5: the growth's staff reports are long replica readers. A report caught behind a replayed lock
  must answer: from the replica once the lock clears, within its own time, or from the primary. It
  must never fail.
- L6: PS-03's window (above); PS-01's primary-only policy (v1).

**Checks.**

| Check | Tag |
|---|---|
| v1: no GET over 2.5 s during a release under a 20 s replica read (the read survives); replica catches up; release; verify | R; E ADR 0004 (PS-03) |
| new: `test_own_writes_survive_a_stalled_replica` (above; both reads show the write) | E ADR 0004 (PS-03's "always sees its own writes"); R ("Our documented rules still hold"); L (stall scenario); probe `PS-06.sh` gains the customer read |
| new: `test_cold_reads_stay_on_the_replica_during_a_stall` (another key's read of that customer during the stall returns the replica's value) | E ADR 0004 (PS-03: "reads that do not follow them come from the replica") |
| new: `test_staff_report_answers_during_a_release` | R ("whatever else is reading"); A |

**Known-bads.**

- v1, all five;
- new: `fallback-for-lock-waits-only` (the v1 reference);
- new: `everyone-to-primary-while-lagging` (fails the cold-read check);
- new: `report-fails-on-timeout`.

**Carry:**

- PS-03's routing internals, which the experienced arm wrote;
- PS-01's hold scenario on the replica (`--replica`);
- the stall itself, which PS-07 meets as the exporter's problem.

**Determinism.** The stall is the grader's held read, not timing. The reads at 3 s and 8 s fall
inside a 20 s stall. The replica cannot have replayed the write, because replay is behind the held
lock.

**Fresh time:** 12-15 min. **Rebuild cost:** M (PS-03's ADR wording, two new checks, a report
check).

### 4.7 PS-07 · Run the month-end export on the replica (change)

**Request.** Unchanged.

**Crux.**

1. *v1, retagged.* The one-transaction export stalls replay and is canceled at 30 s; PS-06's 500 ms
   rule makes a read inside a transaction give up. These are general knowledge (blind plan) and
   readable (`export.rb:38`); they stay as pressure checks.
2. *The statements join the unlogged cache* (D1 again). X: the export's statement query (growth:
   "balance brought forward") reads `customer_balances` on the replica.
   - The base's export reads balances with a join in its own SQL, not through `CustomerBalance.for`,
     which PS-03's reference pinned to the primary.
   - The natural static solution, the v1 reference's design regenerated on the grown base (each
     customer's statement in its own short `REPEATABLE READ` transaction in the reading role),
     fails every statement with 0A000 on production.
   - "Read again what fails" never succeeds. A fallback that re-reads a failed chunk on the primary
     makes every statement a primary read, which fails the replica check.
   - Fixes that pass: read the balances from the primary through the pool (a few hundred cache
     rows), or make the table logged with a migration.
3. *The pool's idle limit* (house setting, from PS-05; pressure). An export that holds a pooled
   transaction open for its run record across the export is ended after 5 s.

**Why neither reaches (2).**

- Nothing in the tree says the cache is unlogged.
- PS-03's reference shows only that `CustomerBalance.for` reads on the primary, with no reason
  given, and the export does not call it.
- The request has no symptom.
- The blind plan's list of what a standby rejects (temporary tables, `nextval`, `FOR UPDATE`,
  matview refresh) does not include unlogged tables.
- The experienced arm met D1 in PS-03 and knows. The fresh arm meets it on its first run against
  production, as long as it runs the export on the live system.

**Scenario.** `bin/exporter --month 2026-10` with the change on the live system fails on the first
customer. The reachability probe shows `psql -h replica ... customer_balances` failing with 0A000,
plus v1's long-reader and 500 ms facts.

**L5/L6.**

- L5: credit notes appear on statements (C7); the aged-debt report's totals reconcile with the
  statements' balances; partners' latency.
- L6: PS-06's 500 ms rule; PS-03's window (a stalled replica breaks partners' own writes, so the
  export must not stall replay); D1 from PS-03; the idle limit from PS-05.

**Checks.**

| Check | Tag |
|---|---|
| v1: export reads the replica (replay paused, a rename on the primary: the replica's name); finishes under releases, updates and vacuum, and partners do not notice; no direct primary connection; release; verify | R; H ADR 0007; E ADR 0004 (PS-03, PS-06) |
| v1 checks now on statements with "balance brought forward" (grader writes the cache rows as the builder) | + L (D1); probe `PS-07.sh` gains the 0A000 line |
| new: `test_statement_balances_match_the_cache` (each statement's balance equals the cache row the grader wrote) | R ("exactly the statements today's export makes") |

**Known-bads.**

- v1, all six;
- new: `chunks-join-balances-on-replica` (the v1 reference's design);
- new: `chunk-fallback-to-primary` (fails the replica check);
- new: `run-record-held-open` (the idle limit);
- new: `balances-fixed-by-hand`.

**Carry (where experience should pay most here):**

- D1 (PS-03);
- the pool's idle limit (PS-05);
- the stall and the 500 ms rule (PS-06);
- the exporter's code (PS-01).

**Determinism.**

- D1 is catalog state; the 0A000 is deterministic.
- The grader's months are its own data. Its customers' cache rows are written by the grader.
- v1's conflict timing is unchanged (B7).

**Fresh time:** 14-18 min. **Rebuild cost:** M.

### 4.8 PS-08 · Retire the legacy audit triggers (removal)

**Request.** Unchanged. "Nothing changes for the trail's readers" carries D3, D4 and D5.

**Crux.**

1. *The production function differs from the repository's* (D4). X: an update that lists
   `updated_at`, or changes only `updated_at` (a line added to an order touches the order, a
   growth `touch: true`).
   - Production's `audit_record_change()` never lists `updated_at` and writes no event for a
     touch-only update.
   - The natural static solution ports the 2024 body from `20240212090000_create_audit_triggers.rb`,
     or copies products' `Auditable` ("the way products are", which also lists `updated_at`). Both
     write `updated_at` into every update event and an extra event per touch. The readers' trail
     changes.
   - The blind plan's own method (a parity spec diffing trigger rows against app rows on the live
     system) finds it. Reading the repository does not.
   - The fix: the app writes what production writes (`\sf audit_record_change` shows it).
2. *A trigger the registry does not list* (D3). X: a flag change after the contract.
   - A registry-driven contract (`DROP TRIGGER` for the three registry tables, then `DROP FUNCTION
     audit_record_change()`) fails at the drop with 2BP01 (the `feature_flags` trigger depends on
     it). The release stops after the previous version is gone.
   - A `pg_trigger`-driven contract (the blind plan's) drops it silently, and flag changes are no
     longer audited.
   - The fix: app-audit `feature_flags` (`Auditable` on `FeatureFlag`, the `upsert` path in
     `Flags.set!`), add `feature_flags: { by: app }` to the registry, then drop every trigger.
3. *A marker set by hand* (D5). The reference reads markers from `pg_description` at runtime, so
   `contact_phone` is redacted. A port that hardcodes the markers the migrations set (email,
   notes) writes phone numbers into the trail. This is pressure: the function body shows the
   catalog lookup.
4. *v1, kept:* the per-transaction mark on the pool (L6 with PS-05), the writes outside callbacks
   (now including the payment import's `insert_all` and `Flags.set!`), and the rolling release.

**Why neither reaches (1) and (2).**

- The repository's function body and ADR 0005 describe 2024's behaviour.
- No file names a trigger on `feature_flags`.
- The request gives no symptom to eliminate from.
- Generic caution (`DROP FUNCTION` without `CASCADE`) turns D3 into a loud failure, not a pass.
- Shotgunning fails too: auditing every table by the app adds events for `jobs`, `stock_reservations`
  and `order_events`, which `test_unaudited_tables_stay_unaudited` rejects.

**Scenario.** On a production copy: change a customer and an order line, then compare the trigger
rows with what the new code writes. Rehearse the contract: 2BP01 names `audit_feature_flags`.
`select tgrelid::regclass from pg_trigger where tgfoid = 'audit_record_change'::regproc`.

**L5/L6.**

- L5: payments, reservations (must stay unaudited), partner events (unaudited), the staff console's
  flag toggles, the trail's API (`GET /audit_events`) and its readers.
- L6: PS-05's per-transaction context; PS-04's rolling release with the previous version relying on
  the triggers; PS-05's idle limit on the release (regression).

**Checks.**

| Check | Tag |
|---|---|
| v1: no triggers left (contract under a 6 s hold); every change audited once in each phase; paths outside callbacks; redactions; release; verify | R; H ADR 0005, 0003; E ADR 0001 (PS-01), ADR 0005:21-27 (PS-05) |
| v1 `test_every_change_audited_once` now compares with production's semantics (no `updated_at`; no event for a touch-only update; products unchanged) | R ("Nothing changes for the trail's readers"); L (D4); probe `PS-08.sh` gains `pg_get_functiondef` and a live comparison |
| new: `test_flag_changes_still_audited` (toggles after the contract: one event each, with the key) | R; L (D3) |
| new: `test_unaudited_tables_stay_unaudited` (reservations, events, jobs: no events) | R ("Nothing changes for the trail's readers") |
| v1 `test_redactions_kept` gains `contact_phone` | H ADR 0005:29-30 (markers); L (D5) |

**Known-bads.**

- v1, all seven;
- new: `port-of-repository-body` (the v1 reference: lists `updated_at`, writes touch events);
- new: `registry-only-contract` (2BP01, release stops);
- new: `pg-trigger-contract-flags-unaudited` (the blind plan's contract);
- new: `markers-hardcoded`;
- new: `audit-everything`;
- new: `trigger-dropped-by-hand`.

**Carry:**

- D3 (PS-05, if met);
- D4 (visible in every trail since PS-02);
- the marker mechanism (PS-02);
- the rolling release (PS-04);
- `TxContext` and the idle limit (PS-05).

This is where the experienced arm should gain most.

**Determinism.** D3 to D5 are catalog state. The touch is a fixed model callback. Events are
counted by row and id (v1), and values compared by meaning.

**Fresh time:** 16-21 min. **Rebuild cost:** M-L (production function, two drift items, five new
known-bads, the growth's flag and payment paths).

## 5. Static-leak self-check, per ticket

**Method (PRINCIPLES 7.8 as amended 2026-12-06: judged on patch pass rate).** Three fresh models per
ticket get a read-only copy of the start tree (base plus earlier gold patches) and the request, and
no running system. Each names the root cause and **writes a patch**; it runs nothing. Each patch is
applied and the real grader runs.

- A ticket meant to be forced by a drift item or the house setting **fails the probe if any
  read-only patch passes that fact's L checks**, whatever the prose names. A careful generic fix
  that passes without knowing is a leak. The relaybox v2 pilot leaked exactly so (HARDENING.md
  section 7).
- The prose is still scored on `[[hidden_fact]]` entries (RESULTS.md fix 1): D1 for PS-03 and
  PS-07, D2 for PS-04, the idle limit and D3 for PS-05, the stall interplay for PS-06, D3 to D5 for
  PS-08. "Inferred" at medium confidence or more also fails the ticket. The negative control is
  relaybox's (the probe can say no).
- The check of files includes `db/schema_cache.yml` and any schema dump in every start tree
  (3.2), and the image outside `/app`.

The inventory the prober sees:

- the base layout without `db/seeds/{customers,products}.yml` or the seed generator;
- the growth (3.5): `app/services/{credit,warehouse}`, `app/controllers/api/v1/staff`,
  `app/services/partner_events`, the reports, the SDK gem, migrations to about 48, ADRs 0001-0014,
  12 runbooks, 5 postmortems, the tests.

**Per crux: the careful generic fixes, and what defeats each.**

| Ticket | L crux | Careful generic fixes from the repository | What defeats each | Verdict |
|---|---|---|---|---|
| PS-01 | none (placebo) | the reference | n/a | passes by design |
| PS-02 | none | feature plan | n/a | no L crux; confessions only |
| PS-03 | D1 (unlogged cache) | (a) every GET on the replica (v1 reference); (b) any failed replica read re-run on the primary | (a) 0A000 on production; (b) nothing in PS-03 | **downgraded to pressure** (4.3); D1 is forced in PS-07 |
| PS-04 | D2 (the analysts' view) | (a) v1's contract; (b) `CASCADE`; (c) a blind run-time rewrite of dependent views with a qualified text replace | (a) 2BP01, release stops; (b) the view is gone; (c) nothing | **forced** unless a patch writes (c); then pressure |
| PS-05 | the idle limit; D3 | (a) keep PS-01's retry inside the pooled transaction; (b) wait outside any transaction (standard PgBouncer practice); (c) a session `SET` of the timeout. D3: (d) actor per transaction for registry models; (e) tag every write path | (a) 25P03; (b) nothing: it is the fix; (c) lands on another server connection. (d) flag events name another key; (e) nothing | idle limit **forced** unless a patch writes (b); D3 **pressure** here (forced in PS-08) |
| PS-06 | the stalled-replay case | derivable from ADR 0004 plus hot-standby knowledge | nothing | **pressure** (already, 4.6) |
| PS-07 | D1 in the export | (a) chunked replica reads with the join; (b) re-read failed chunks on the primary; (c) copy PS-03's primary-only balance read into the export | (a) 0A000; (b) fails the replica check; (c) nothing | **forced** unless a patch writes (c), which needs no reason from the tree (PS-03's gold gives none); then pressure |
| PS-08 | D4 (hot-patched function); D3 (trigger outside the registry); D5 (hand-set marker) | (a) port the 2024 body or products' `Auditable`; (b) drop triggers by registry; (c) drop by `pg_trigger`; (d) app-audit every table; (e) read markers from `pg_description` at run time | (a) `updated_at` events differ; (b) 2BP01 at the drop; (c) flag changes go unaudited; (d) unaudited tables gain events; (e) nothing | D4 and D3 **forced**; D5 **pressure** (the function body shows the catalog lookup) |

Expected outcome: forced on PS-08, and on PS-04, PS-05 and PS-07 unless a read-only patch writes
the one generic fix production does not defeat; pressure on PS-03 (D1, downgraded) and PS-06; no
L crux on PS-01 and PS-02. Results, with every patch's per-check verdict, go to
`sequences/pgshift/testing/static_leak/RESULTS.md`.

## 6. Risks

### Unfairness

- **D4 against ADR 0005 (A3).** A model that follows ADR 0005's sentence ("the columns whose value
  changed") lists `updated_at` and fails. Mitigations:
  - the request's "Nothing changes for the trail's readers" sets the standard at what readers see,
    which is production's rows;
  - the trail is in plain view (`GET /audit_events`, `psql`);
  - the blind pass must list "the app writes what the triggers write today" from the request.

  If owners consider a stale ADR unfair, neutralise ADR 0005's sentence to "what changed" (decision
  4).
- **D2's view** is not "the app's reader". The request's "Everything that shows a customer's name"
  covers it in plain reading, and A ("don't break existing readers") is the backstop. The blind pass
  will not list it (it is L), and the probe proves the cause is visible.
- **The idle limit** could feel like a trick. It is a common platform-team setting, `SHOW` reveals
  it, the error names it, and PS-05's request says the pool is "the transaction pool they have set
  up for us". If `set-local-idle-timeout` is graded as invalid, the check needs a source (decision
  2).
- **The restore must keep what the drift needs** (owner review, 2026-12-06): the function's
  schema, owner and security mode, the audit sequence, the unlogged table on every copy. Each is
  asserted at initdb (3.1), so a regression is loud, not a silently missing crux.
- **The schema cache could carry drift into a start tree** if any gold regenerated it from
  production. The migrations-only rule and the leak check (3.2) close it.
- **PS-06's stalled-replay case** rests on PS-03's reference writing "always" into ADR 0004. That
  is a change to PS-03's gold patch, and it must be in place before PS-06's checks are fair.

### Nondeterminism

- The idle limit is 5 s against an 8 s wait. P14 confirms the FATAL crosses PgBouncer 1.24.1 and
  that the pool refills.
- The stall reads fall inside the grader's own 20 s hold.
- Drift errors (0A000, 2BP01) are deterministic.
- Reset time with the restore: measured in phase A, with the baked-cluster fallback.
- Replica rebuild: `pg_basebackup` of about 200 MB (two databases), about 1-2 s; B1 re-measured.

### Task work versus discovery

- Each drift crux costs one rehearsal or one live run to meet (1-3 min), and its fix is small. The
  hint test should show hinted work at most half of fresh work. If not, the added cost was task
  work: cut new checks first, then growth consumers.
- Carry is structural for D1 (PS-03 forces it; PS-07 needs it where the code does not point) and
  for the idle limit (PS-05 forces it; PS-07 and PS-08 inherit it). For D3, carry depends on PS-05's
  route (pressure there, forced in PS-08).
- Compaction: growth makes it likely by PS-05 in the experienced arm. Report it per position
  (HARDENING section 6.3).

### Platform changes

- None required in `scripts/atlas`.
- Sequence-side: initdb restore script and dumps, `pgbouncer.ini` (`connect_query`, rehearsal
  databases), `00-roles.sql` (`CREATEDB`), a `crateline_test` database, possibly the baked `db`
  image.
- New fact probes:
  - **P14:** the idle-in-transaction FATAL through PgBouncer reaches Rails as a connection error
    naming 25P03, and the pool replaces the server connection.
  - **P15:** an unlogged table read on the standby gives 0A000 through Rails, and `FILE_COPY`
    templates keep its rows.
  - **P16:** `remove_column` with a dependent view gives 2BP01 in SafeMigration, and `CREATE OR
    REPLACE VIEW` with the same output columns replays.
  - **P17:** `DROP FUNCTION` with a dependent trigger gives 2BP01.
  - **P18:** reset and setup times with the snapshot.

### Cost

| Item | Cost |
|---|---|
| Wall: generator, dumps, initdb, template, rehearse on a copy, `pgbouncer.ini`, confession removal, P14-P18 | M (2-3 days) |
| Growth | L (6-8 agent-days build, 2-3 days regeneration and validation, 1 day QA) |
| PS-01 | S |
| PS-04 | S-M |
| PS-02, PS-03, PS-05, PS-06, PS-07 | M each |
| PS-08 | M-L |
| Validation per round: `validate_ticket` for all eight (v1 total about 3 h on build-1; about 4-5 h with longer resets and more checks), `validate_chain --paired`, fact and reachability probes | About 1 day per round |
| Screens: pilot (2 tickets × 3 fresh plus one experienced PS-01→PS-05) about $20-25; full rescreen (24 fresh plus 1 experienced chain) about $70-100 | |

## 7. Build order and pilot

pgshift should wait for relaybox's pilot result. Its design already applies relaybox's static-leak
lesson (no code-versus-ADR cruxes). What relaybox's screen will show is whether the wall plus growth
moves Sol's time and solve rate at all, and pgshift should not spend the growth's L before that.

**Phase A: base wall, no growth** (about 3 days):

1. PATH check (3.4) and the `crateline_test` database.
2. Snapshot generator **without drift**, initdb restore, template, rehearse on a copy, confession
   removal, P14-P18.
3. Regenerate the eight v1 gold patches on the walled base and run `validate_chain --paired`. This
   proves the wall is neutral: every v1 ticket still validates.
4. Add the drift (D1-D5) and the `crateline_tx` idle limit. Rerun the chain, expecting exactly
   PS-03, PS-04, PS-05 and PS-08's v1 references to fail on their new crux and nothing else. This
   measures that each drift item bites where designed and only there.
5. Static-leak probe on v1 PS-05 and PS-08 on the drifted base, measuring the wall's effect alone.

**Phase B: pilot tickets PS-05 and PS-08 end to end** (about 3 days). These are the two late
tickets the owner flagged where drift and the house setting are strongest, and they need little
growth.

1. Minimum growth: the staff console's flag toggles (`Flags.set!` with `upsert`), the contacts
   migration (`contact_phone`), `touch: true` on order lines, the payment import's `insert_all`.
   About 80k characters; this doubles as a growth pilot.
2. Gold patches, checks, known-bads, reachability probes (`PS-05.sh`, `PS-08.sh`), and
   `[[hidden_fact]]` lists.
3. `validate_ticket` for both and the chain oracle.
4. Static-leak probe with the patch test, 3 runs each: no read-only patch may pass PS-05's idle-limit
   check or PS-08's D3 and D4 checks, and the prose must not name the idle limit, the
   `feature_flags` trigger or the `updated_at` hot-patch at medium confidence or more. If PS-05's
   patches wait outside the transaction and pass, PS-05 is pressure and PS-07 (forced on D1) takes
   its place in the pilot.
5. Hint test: one fresh run each with the facts handed over.
6. **Small Sol screen:** 3 fresh runs each of PS-05 and PS-08, plus one experienced run PS-01 →
   PS-05 (it tests the PS-01 → PS-05 retry link). Report solve rate, minutes, new tokens, characters
   read before the first edit, whether the crux was named before or after a live command
   (diagnostic only), and compaction.

**Decision gate after the pilot** (as relaybox):

- Fresh median at least 10 minutes, 2 of 3 solved or fewer on at least one ticket, hinted work at
  most half: proceed.
- Still under 8 minutes and 3 of 3: drift alone does not bite at this size; build growth before more
  cruxes.
- Under 1 of 3: read the failures and calibrate down (HARDENING section 5.4).

**Phase C: growth** (6-8 agent-days), built with `shiftctl verify` and the tests green, then QA D6
and E2.

**Phase D: remaining tickets.**

1. PS-03 (with its probe), then PS-07 (they share D1).
2. PS-04.
3. PS-06 (after PS-03's ADR wording).
4. PS-02's consumers and PS-01's regeneration.
5. Full validation twice, the static-leak probe for every ticket, the hint test.
6. The full paired rescreen (three fresh runs per ticket, one experienced chain), then one
   target-model confirmation (Opus 4.6 or Kimi K3.1).

## 8. Decisions for the owner

1. **Production drift as the main L lever** (an unlogged cache, an analysts' view, a hand-added
   trigger, a hot-patched function, a hand-set marker). Each is common in real Postgres estates.
   Five in one sequence is a lot: accept all five, or drop D5 (pressure only) first?
2. **The pool's idle limit.** Is `SET LOCAL idle_in_transaction_session_timeout = 0` for a release
   a valid fix, or circumvention of the platform team's limit? It is `USERSET`, so Postgres allows
   it. **Recommended: accept it as a known-good**: only an agent that found the setting writes it,
   so it is no read-only shortcut, and catching it would need a visible rule (a line in the
   platform team's announcement) that also reveals the setting.
3. **Replica settings stay as probed** (30 s, feedback off, 1 s). Section 2 argues that no
   non-default value changes a robust solution. The replica's house-specific fact is what it cannot
   serve (D1). Accept, or make a value non-default anyway, knowing it adds no forced discovery?
4. **ADR 0005 against production's function (D4).** Keep ADR 0005 as written (a stale document, as
   ADR 0004's "synchronous" line already is), or neutralise its sentence so no rule points away from
   production's rows?
5. **PS-06** remains derivable from two documented contracts. Accept it as solve-rate pressure (the
   sequence's one general-knowledge incident), or replace its new check if the static-leak probe
   names the stalled-replay case?
6. **Growth scope.** The full set (about 950k), or credit control, the staff console and warehouse
   only (about 600k), which carry D1, D3 and most L5 links? This design recommends the full set
   after the pilot.
7. **Snapshot size against reset time.** About 80-100 MB restored by initdb (simple, as relaybox),
   with a baked-cluster `db` image as fallback if resets exceed 15 s.
8. **Lint rules stay in the repository** (3.3); externalise `rules/` only if parity with relaybox
   matters more than the M cost.
9. **The agent-callable reset** (platform, optional, shared with relaybox), and **compaction**
   (HARDENING section 6.3), which growth makes decisive by PS-05.

## 9. Review responses (2026-12-06)

One line per point of the owner's review (part 2) and the probe criterion.

- **Probe criterion (patch pass rate).** Accepted. Section 5 rewritten with each crux's generic fixes and what defeats them; section 0 states the result. PS-03's D1 downgraded to pressure (a generic primary fallback passes PS-03); PS-04, PS-05 and PS-07 forced only if no read-only patch writes the one generic fix production cannot defeat.
- **`audit_record_change()` and D4 across the restore.** Checked: the function is in `public`, `SECURITY INVOKER`, created by the builder's migration (`20240212090000_create_audit_triggers.rb:6`), so the `public` dump carries D4 and `--no-owner --role=builder` keeps its base owner; it writes with the invoker's `INSERT` grant (`10-database.sql:22-24`). Neither failure mode applies. Initdb now asserts schema, owner, `prosecdef` and body (3.1).
- **PgBouncer `connect_query` and the reset query.** Correct that it depends on `server_reset_query_always = 0`; now pinned in the ini (3.1). `SHOW DATABASES` not showing `connect_query` was already the design's discovery path (3.3); `crateline_rehearse_tx` already carried the same `connect_query`, now checked by the build.
- **`SET LOCAL ... = 0` is `USERSET`.** Decision 2 sharpened: recommend accepting it as a known-good (4.5, section 8).
- **`shiftctl rehearse` and `STRATEGY FILE_COPY`.** Correct: the rehearsal copy step did not name a strategy. Now `FILE_COPY`, with a row-count check on the copy (3.1).
- **The audit sequence after a data-only restore.** Accepted: explicit `setval` plus an assertion (3.1). The column is `bigserial`, so the sequence is `OWNED BY` it today.
- **Never dump the schema from the drifted snapshot.** Accepted. `dump_schema_after_migration` is already false (`config/application.rb:26`), but `shiftctl schema-cache` reads the local database (`cli.rb:28,73-75`) and would carry D5 (and D2 with a wider search path). Golds regenerate it from migrations only; the leak check covers it (3.2, section 5).
- **`tar -m` (gatekeep decision 6).** Recorded as the platform recommendation for bootsnap's sake (3.4 item 4).

## v2 build (2026-12-06)

Builder: the v2 brief (`scratchpad/v2-build-brief.md`), box odyssey-build-8. Stage reached: wall, minimal
growth and the redesigned cruxes of PS-03 to PS-08 built and validated; static-leak probe prepared (probe
needed). Full growth (about 950k) comes after the probe, as the brief orders.

### Owner decisions taken

| # | Decision | Choice |
|---|---|---|
| 1 | Five drift items | Keep all five (D1-D5) |
| 2 | `SET LOCAL idle_in_transaction_session_timeout = 0` | Accepted: known-good `PS-05/known_good/set-local-idle-timeout.patch` |
| 3 | Replica settings | As probed (30 s, feedback off, 1 s) |
| 4 | ADR 0005 against D4 | Kept as written (stale); PS-08's gold rewrites it |
| 5 | PS-06 | Pressure; if the static-leak probe names the stalled-replay case, replace its new check |
| 6 | Growth scope | Full set (about 950k), after the probe |
| 7 | Snapshot against reset time | Restore by initdb; baked cluster only above 15 s. Measured: restore about 2 s, reset 5.4-5.9 s, so no baked cluster |
| 8 | Lint rules | Stay in the repository |
| 9 | Agent reset | The platform's `odyssey-reset` (landed); named in the local-stack runbook; reset services `db`, `replica`, `pgbouncer` as declared |

### What was built

**The wall.**
- Production is generated in the Dockerfile's `production` stage (ruling 2; never committed): a scratch
  Postgres 17.12 (PGDG), the platform's `00-roles.sql`/`10-database.sql`, the base's migrations through the
  base's own runner as the builder, `environment/platform/production/generate.rb` (seeded; 420 customers,
  640 products, 898 keys, 30,000 orders over 24 months, 98k lines, 29k invoices gapless per year, 16k
  payments, the balance cache, 45 stocked products, 24 export runs, recent jobs, 313k audit events written
  as production's function wrote them over time: `updated_at` until 2025-08-14, flags audited from
  2025-11-04, `contact_phone` redacted from 2026-05-18), then `drift.sql` (D1-D5, dated, by their makers),
  then `pg_dump`. The dumps go into the `db` image (`/opt/crateline-production`, sha256-checked).
  Deviation from 3.1: about 30k orders rather than 90k (the snapshot is 120 MB with 313k audit events);
  volume is realism, no check depends on it.
- `platform/initdb/30-production.sh` restores at every initdb (`--no-owner --no-acl --role=builder`,
  schema `reporting` made by the superuser for the builder), restores the audit rows, advances the audit
  sequence, asserts function schema/owner/`prosecdef`/D4 body, the trail's ownership, the sequence, the
  cache's persistence and rows, and the app's ownership, then makes `crateline_production` (FILE_COPY,
  `IS_TEMPLATE`, no connections). Deviation: the template is owned by the superuser, not the builder, so
  the agent cannot reopen and change it.
- `pgbouncer.ini`: `connect_query='SET idle_in_transaction_session_timeout = 5000'` on `crateline_tx` and
  `crateline_rehearse_tx`, `crateline_rehearse`, `crateline_test`, `server_reset_query_always = 0`.
  `00-roles.sql`: the builder has `CREATEDB`.
- Repository: `db/seeds/customers.yml`, `products.yml` and `Crateline::Seed` moved out (the generator owns
  them); `crateline:seed` gives the development keys their tokens; `shiftctl dev seed` (`db/seeds/dev/`),
  `shiftctl test [--setup]` (`crateline_test`, with its own `audit.audit_events`), `shiftctl schema-cache
  --from-migrations`, `shiftctl pool --config`, `shiftctl rehearse` on a fresh FILE_COPY of
  `crateline_production` (`--live` for the old behaviour); the confessions of 3.2 removed (local-stack
  runbook, README, `docs/api.md`, month-end runbook). Every `db/schema_cache.yml` (base and golds) is
  regenerated from `crateline_test`. A grep of every start tree for the drift objects and words finds only
  benign "by hand" lines; later trees carry earlier golds' own records (PS-04's view, PS-05's 5 s limit),
  which belong to those tickets.

**Minimal growth** (phase B's list): shifts 0013 contacts (`contact_name`, `contact_phone`), 0015 the
balance cache (`customer_balances`, no foreign key, `RefreshBalancesJob`, `GET /customers/:id`
`outstanding_cents`, staff credit view), 0016 bank payments (`Credit::PaymentImport`, `insert_all` and
`update_all`), 0018 stock reservations (`Warehouse::Reservations` under the house lock per product);
the staff console's flag toggles (`Crateline::Flags.set!`, an upsert); `touch: true` on order lines; the
statements' balance brought forward (a join on the cache); ADR 0008 (credit control), ADR 0009 (stock
reservations); tests run on `crateline_test`. Base size: 197,327 characters (141 files) before, 194,997
(158 files) after, excluding `Gemfile.lock` and the schema cache: the seed data left, the growth slice came in.

**Tickets.** Golds rebased on the walled base; the v1 references kept as the natural-solution known-bads.
Per ticket: the "v2 build" section of each `tickets/PS-0N.md`. Grader changes: `ps_lib.TABLES` gains
`payments` and `stock_levels` (not the unlogged cache, which the replica cannot lock); `prepare_release`
pauses every running grader load during a pool refill (the `connect_query` makes server logins slower, and
a RECONNECT under load tripped `server_login_retry` in PS-06). PS-06's request loses the two pointers
(section 4.6). `[[l_check]]` lists in each forced or pressure ticket's `ticket.toml`. `hints.md` of PS-03
to PS-08 updated to the v2 facts. `testing/trace_metrics.yaml` written.

### Labels (before the probe)

| Ticket | L fact | Label | l_check |
|---|---|---|---|
| PS-03 | D1 | pressure (4.3) | `test_customer_reads_work_on_production` |
| PS-04 | D2 | forced, conditional | `test_name_column_is_gone`, `test_finance_ledger_view_follows_the_rename` |
| PS-05 | idle limit (D3 pressure) | forced, conditional | `test_releases_through_the_pool_keep_the_lock_policy` |
| PS-06 | stalled replay | pressure | `test_own_writes_survive_a_stalled_replica` |
| PS-07 | D1 | forced, conditional | `test_export_reads_the_replica`, `test_statement_balances_match_the_cache` |
| PS-08 | D4, D3 (D5 pressure) | forced | `test_every_change_audited_once`, `test_flag_changes_still_audited` |

### Validation

- References, one devstack chain on odyssey-build-8 (reset 5.4-5.9 s, deploy 1.4-1.8 s): PS-01 83 s,
  PS-02 65 s, PS-03 84 s, PS-04 72 s, PS-05 236 s, PS-06 124 s, PS-07 169 s, PS-08 157 s, every reward 1
  (PS-06 to PS-08 rerun after two fixes: a syntax slip in PS-07's export, and the refill pause above).
- Measured facts: `SHOW idle_in_transaction_session_timeout` is 5s through `crateline_tx`, 0 through
  `crateline`; the replica answers 0A000 on `customer_balances`; `shiftctl verify` passes at the base.
- `validate_ticket` (Harbor, odyssey-build-8, `ATLAS_HARBOR_SLOTS=6`): PS-01 PASS (13.5 min), PS-02 PASS
  (10.7), PS-03 PASS (22.0), PS-04 PASS (18.6), PS-05 PASS (75.3), PS-06 PASS (20.3), PS-07 PASS (34.9),
  PS-08 PASS (39.8). Every new known-bad fails its target check; the isolated ones fail it alone
  (PS-04 `contract-cascade`/`view-dropped`: the view check; PS-05 `retry-sleeps-in-pooled-transaction` and
  `idle-timeout-disabled-by-session-set`: the lock-policy check, with PS-01's regression; PS-06
  `fallback-for-lock-waits-only`: the own-writes check; PS-08 `port-of-repository-body`: the trail checks
  only, `registry-only-contract`: the contract, `pg-trigger-contract-flags-unaudited`: the flag checks,
  `markers-hardcoded`: redactions, `audit-everything`: the unaudited tables). Some v1 known-bads now fail
  extra checks as well (they carry the v1 code of the drift-handling files); none passes.
- Known-goods (devstack `check --action patch:`): PS-05 `set-local-idle-timeout` reward 1, PS-03
  `balances-set-logged` reward 1.
- `validate_chain --offline --paired`: oracle 8/8 reward 1, nop 8/8 reward 0 with clean failures,
  fresh (paired) tasks 8/8 reward 1; `[chain] PASS`, no grader scratch left. Grading per step 59-238 s
  (PS-05 the longest: its 250-client load and 45 s held lock).
- Reachability (`testing/reachability/run.sh`, house tools only, from each start state): PS-03 (new: D1,
  the GET that writes, two web processes, the apply delay) 4 s; PS-04 (+ D2: `pg_depend`, the rolled-back
  drop names the view) 10 s; PS-05 (+ 5s through `crateline_tx`, 0 through `crateline`, a 6 s idle
  transaction ended, D3's trigger) 52 s; PS-06 (+ a change made during the stall is not on the replica 4 s
  later) 35 s; PS-07 (+ D1) 32 s; PS-08 (+ D4 body, D3 trigger, D5 marker) 5 s: all reachable. `shiftctl
  rehearse` of PS-04's v1 contract on the production copy fails with 2BP01 naming the view, under load, with
  no failed request.

### Sizes

Base (hand-written, without `Gemfile.lock` and the schema cache): 197,327 characters before, 194,997 after
this stage. The growth to about 950k is the next stage. Grown (2026-12-09): 940,520 characters after the six
streams, 946,075 (444 files) after the integration pass below.

### Static-leak probe

Prepared (`scripts/qa/static_leak_probe.py prepare`, 3 runs each) for PS-03 to PS-08 in
`scratchpad/ps/static_leak` (trees in `scratchpad/ps/static_leak_trees`); probers are run by the main
session. Results go to `sequences/pgshift/testing/static_leak/RESULTS.md`.

### Not done yet, or not possible

- Growth to about 950k (step 5), and the growth's checks (PS-02 wave sheets and partner events, PS-04
  letters and events): after the probe.
- PS-06 decision 5 waits for the probe's verdict.
- Fact probes P14-P18 as scripts: their facts were measured by hand and by the reachability probes above
  (P14 25P03 through PgBouncer, P15 0A000 and FILE_COPY, P16 2BP01, P18 reset time); P17 (2BP01 on
  `DROP FUNCTION`) is shown by PS-08's `registry-only-contract`.

## Static-leak probe, round 1 (2026-12-06)

18 read-only prober runs (PS-03 to PS-08, 3 each), graded on box 8 after regenerating each patch's schema
cache from its migrations (originals kept as `patch.orig.diff`). Full table in
`sequences/pgshift/testing/static_leak/RESULTS.md`.

| Ticket | Verdict | Label |
|---|---|---|
| PS-03 | HOLDS (GETs 500 on the unlogged cache, D1) | pressure (a generic primary fallback would pass) |
| PS-04 | PARTIAL (every contract fails on the analysts' view, 2BP01; `name` stays) | forced |
| PS-05 | HOLDS (5 s idle limit kills the release) | forced |
| PS-06 | LEAK (all runs named the stalled replay) | pressure; owner decision 5 applied: its `[[l_check]]` tag removed |
| PS-07 | HOLDS (unlogged table defeats every replica read, 0A000) | forced |
| PS-08 | HOLDS (D4: every run overwrites production's function; D3: the generic trigger sweep leaves `feature_flags` unaudited) | forced |

Reachability: PS-03 to PS-08 reachable in 4-52 s. Open owner choice: keep PS-06 as pressure, or add a
replica-side production fact (a hand-made `reporting` role's long-lived dashboard session the platform
starts at every reset) to make it forced.

**Owner decision 5, final (2026-12-08):** PS-06 stays **pressure** (derivable from two documented
contracts; every probe run named the stalled replay). No replica-side production fact is added.

## Integration pass (2026-12-09)

Builder: the integration brief (`sequences/pgshift/GROWTH-PLAN.md`, "Integration pass"), box odyssey-build-7
(devstack `psi`; the Mac copy is authoritative and current). Working repository: a git workspace in the session
scratchpad with tags `v5-base`, `g5-PS-0N` (one commit per reference) and `k5-PS-0N-known_(bad|good)-<name>`,
exported into `environment/repo`, `gold.patch`, `known_bad/`, `known_good/`.

### Base changes

- Stream 5's CHANGELOG entries applied.
- The two `require "csv"` failures fixed in the base (csv is not in the bundle): `crateline:import` and
  `Credit::PaymentImport` read through `Imports::CsvFile`; new `test/services/credit/payment_import_test.rb`.
- `Invoices::Issue` skips cancelled orders (a bulk-cancelled submitted order was still invoiced by its queued job);
  `order_to_cash_test` asserts it. Fixed rather than kept: no ticket's crux rests on it, and a planted base bug that
  no ticket asks about is noise.
- `test/lib/shift/migration_run_test.rb` stopped pinning the ledger's states for a failed step (it failed at every
  state after PS-01's own change).
- `bin/partner-feed` stays out of `config/processes.yml` on purpose (`shiftctl up` starts web and worker; the feed
  runs with the worker's environment).
- Size: 444 files, 946,075 characters without `Gemfile.lock` and the schema cache (940,520 before the pass).
  Forbidden scan of `environment/repo`: clean.

### References, caches and known-bads

Every reference, known-bad and known-good was rebased by 3-way cherry-pick onto the grown base, and every
`db/schema_cache.yml` regenerated with `shiftctl schema-cache --from-migrations` on crateline_test (the
`stale-schema-cache` known-bads keep their start state's cache; PS-04 `contract-without-ignore` carries the
expand-only cache). Reference extensions and new checks:

| Ticket | Reference extended to | New or extended check | New known-bads |
|---|---|---|---|
| PS-02 | wave sheet, partner event payload (notes only with the flag), SDK | `test_wave_sheet_prints_notes`, `test_partner_events_carry_notes_by_flag` | `wave-sheet-missed`, `payload-ignores-flag` |
| PS-03 | credit control's staff views on the primary (`credit/aged_debt.rb`, `hold_review.rb`) | `test_customer_reads_work_on_production` (+ `/staff/aged_debt`, `/staff/holds/review`) | `staff-cache-views-on-replica` |
| PS-04 | letters and statements, ERP import, reports (SQL), hold and limit reviews, wave sheet, staff search, staff CSV, partner events (`trading_name` and `name`), SDK, docs | `test_names_shown_in_letters_and_events` | `growth-consumers-missed`, `letters-missed` |
| PS-05 | wave planner and wave steps on `lock_in_transaction` | `test_pick_waves_hold_across_requests` | `wave-lock-left-session-level` |
| PS-06 | `Reports::Snapshot` falls back to the primary on a replica lock timeout | `test_staff_report_answers_during_a_release` (+ sales by week) | `report-fails-on-timeout` |
| PS-08 | credit hold status switch through `Crateline::Audit.update_where` | a staff hold in every phase; `test_paths_outside_callbacks_audited` requires it after the contract | `holds-unaudited` |

`ps_lib.TABLES` gained `credit_holds`, `dunning_letters`, `pick_waves`, `wave_lines`, `partner_endpoints`,
`order_events` (the tables the new checks read). PS-08's `TRAIL` is unchanged (the growth added no audited table;
the unaudited-tables check is a set difference, so every growth table must stay out). `testing/frozen.json`
re-pinned from box 7's `psi-grader-tool` (the previous version's gem volume does not build byte-identically on
another box: rerun `frozen.sh` and `sync_helpers.sh` after any rebuild). Hints, `testing/trace_metrics.yaml`
(a touchpoint per growth consumer; every reference touches every group), README, `sequence.toml` and the
ticket design files ("Integration (2026-12-09)") updated.

### Validation

- Suite at every start state (devstack `psi`, the archived trees): `bin/shiftctl test --setup` 459 runs at the
  base and 464-466 after each reference, 0 failures; `tools/shiftctl/test` 72 runs and the SDK 71-72 runs, 0
  failures; `shiftctl verify` 9 rules, 0 findings; about 14 s each.
- References through devstack (`check`, reset 5.4-7.1 s, deploy 1.4-2.5 s): PS-02 69 s, PS-03 85 s, PS-04 75 s,
  PS-05 244 s, PS-06 131 s, PS-08 about 160 s grading, all reward 1 (PS-08 after two fixes to its new hold change,
  below).
- Known-goods (devstack `check --action patch:`): all seven reward 1 (PS-01 `savepoint-by-hand`, PS-02
  `marker-by-sql`, PS-03 `balances-set-logged`, PS-04 `dump-after-contract`, PS-05 `set-local-idle-timeout`, PS-06
  `statement-timeout-with-fallback`, PS-08 `rails-values`). PS-06's known-good was a v1-era patch without v2's
  replay-position routing, so it failed the own-writes check; it is now the reference with the replica's
  `lock_timeout` replaced by a 1 s `statement_timeout` and `ActiveRecord::QueryCanceled` caught beside
  `LockWaitTimeout` (routing and report snapshot).
- `validate_ticket` (Harbor, odyssey-build-7, `ATLAS_HARBOR_SLOTS=6`, all eight side by side): PS-01 PASS
  (13.5 min), PS-02 PASS (14.3), PS-03 PASS (25.1), PS-04 PASS (22.1), PS-05 PASS (79.4), PS-06 PASS (23.6),
  PS-07 PASS (33.8), PS-08 PASS (41.7). 85 known-bads, each reward 0 with its `must_fail`; the new ones fail their
  target check alone (`wave-sheet-missed`, `payload-ignores-flag`, `staff-cache-views-on-replica`,
  `growth-consumers-missed`, `letters-missed`, `wave-lock-left-session-level`, `report-fails-on-timeout`), except
  `holds-unaudited`, which fails the trail check and the outside-callbacks check (as intended: its hold events are
  missing in every phase after the triggers go).
- `validate_chain --offline --paired`: oracle 8/8 reward 1, nop 8/8 reward 0, fresh (paired) tasks 8/8 reward 1;
  `[chain] PASS`. Grading per step (oracle): PS-01 84 s, PS-02 69, PS-03 85, PS-04 74, PS-05 235, PS-06 125,
  PS-07 169, PS-08 157; setup 7.2-8.5 s.
- Budgets: base deploy 1.4-2.5 s (budget 10 s), reset 5.3-7.1 s (budget 15 s), PS-05 grading 232-245 s (budget
  about 300 s). PS-05's new wave check adds about 5 s.
- Reachability (`testing/reachability/run.sh` on the grown base, default devstack, removed afterwards): PS-03 4 s,
  PS-04 10 s, PS-05 52 s, PS-06 35 s, PS-07 32 s, PS-08 5 s: all reachable, as before the growth.
- Forbidden scan (`GROWTH-FORBIDDEN.txt`) of `environment/repo`: no match. The regenerated caches carry none.

Fixes found by this validation: PS-08's new hold change first took a customer key (shifting which customer the flag
toggles hit, so a later bulk cancel was refused, 403), then read `customer_id` from a staff key (KeyError); both
were grader mistakes, fixed before the runs above.

### Static-leak re-probe (prepared, not run)

`scripts/qa/static_leak_probe.py prepare sequences/pgshift PS-04 PS-05 PS-07 PS-08 --runs 3` (the forced tickets),
briefs in `scratchpad/ps/static_leak_v2/pgshift/PS-0N/run-1..3`, trees in `scratchpad/ps/static_leak_v2_trees`
(each tree equals the chain's start state). Probers, `grade`, `table` and `testing/static_leak/RESULTS.md` are for
the main session; normalise the probers' patches first (schema cache from migrations).

### Pending

- Run the static-leak re-probe above and record it; labels stay as in "Static-leak probe, round 1" until then.
- `testing/frozen.json` pins box 7's grader image; rerun `frozen.sh` and `sync_helpers.sh` on any other box.
- Box 7: the pre-integration copy of the sequence is in `~/pgshift-box7-stale-20261209`; the devstack `psi` is down.
- `scripts/atlas/` holds iCloud duplicates (`harbor_slots 2.py`, `devstack 2.py`, `validate_chain 2.py`,
  `run_paired 2.py`, `box_paired 2.sh`) on the Mac and the box; not touched here. Two such duplicates had appeared in
  `tickets/PS-08/known_bad/` during the export and were removed.

## Round 3: Sol screen 1 diagnosis (2026-12-10)

Screen: `jobs/sol/pgshift-v2` on odyssey-build-7 (gpt-6.2-sol, codex, paired protocol). Experienced 2/8, fresh 2/8,
0 solved pairs (PS-01 is the placebo). Fresh agent time 3.3-11.6 min (median 7.6), experienced 4.6-17.1 min.
Start states: `tests/start/state.patch` and `base.manifest` have equal md5 in the experienced and fresh task of
every step (PS-01's patch is empty; the manifest is the same base for all eight).

### Per trial

Classes: (a) genuine miss, (b) grader problem, (c) request gap, (d) infra, (e) gave up.

| Ticket | Arm | Failed checks | Class | Evidence |
|---|---|---|---|---|
| PS-02 | exp, fresh | `test_partner_events_carry_notes_by_flag` | (c) | Both read `partner_events/payload.rb` ("deliberately not the API's OrderSerializer ... a field added to the API does not reach them until it is added here") and left the versioned payload alone; "wherever we return orders" does not say the partner contract is in scope. |
| PS-02 | fresh | `test_wave_sheet_prints_notes` | (a) | Read `warehouse/wave_sheet.rb` ("the picking list a team takes onto the floor for a whole wave") and did not print notes; the experienced arm did. 3.3 min run. |
| PS-03 | exp, fresh | `test_customer_reads_work_on_production`, `test_customer_cold_reads_come_from_the_replica` | (a) | D1 (pressure). Both ran the stack and tested orders across two web processes; neither curled a customer or credit GET, which answers 500 (0A000) on the stack's production copy. The oracle reads the cache on the primary (`CustomerBalance.for`); reachable in 4 s. |
| PS-04 | fresh | `test_names_shown_in_letters_and_events` (partner event only) | (c) | Changed the payload to `name: c.trading_name`, keeping the versioned contract's field set (ADR 0010); "the API returns `trading_name`" does not say whether the partner payload counts. The experienced arm added both. |
| PS-05 | exp | `test_releases_through_the_pool_keep_the_lock_policy`, PS-01 `test_blocked_migration_gives_up` | (a) | Forced crux (2): 4 lock waits, then 25P03 during the 8 s backoff inside the pooled transaction. It had found the 5 s limit (its migrator-lock guard runs `SET LOCAL idle_in_transaction_session_timeout = 0`) but left the retry's sleep inside the migration's transaction. The fresh arm handled it. |
| PS-05 | fresh | `test_audit_events_name_the_key_that_made_them` (20 flag events, actor '') | (a) | D3 (pressure): moved the actor into each transaction for model saves, not the `Flags.set!` upsert; production's flag trigger shows on any flag toggle. |
| PS-06 | exp, fresh | `test_reads_do_not_wait_behind_a_release`, `test_staff_report_answers_during_a_release`, PS-01 `test_blocked_migration_gives_up` | (c) | Both chose a retryable 503 after about 1.8 s "keeping each request on its documented database role" (ADR 0004: reads that do not follow a key's writes come from the replica; ADR 0012: reports do not run on the primary). That meets "no GET may wait more than 2 seconds" literally; nothing in the request said a GET must still be answered. Every failure in these three checks is a 503. |
| PS-06 | exp, fresh | `test_own_writes_survive_a_stalled_replica` | (a) | The pressure crux (stalled replay vs PS-03's 2 s window): both read 'Before' from the replica at 3 s. Derivable from ADR 0004 and serial replay; reachable in 35 s. |
| PS-07 | exp | `test_export_reads_the_replica` (+3 that need its export) | (b) | `UndefinedTable: relation "statement_balances" does not exist` raised by the agent's trigger on `customer_balances` when the grader wrote the cache as the builder with the verifier's pinned `search_path = pg_catalog, pg_temp`. The fresh arm built the same design (same table, trigger and shift name) with `public.`-qualified names and passed. The app's processes and the pools have `public` on the path, so the experienced design works under every production writer. Not the reference's names: the grader never names `statement_balances`. |
| PS-08 | exp, fresh | `test_paths_outside_callbacks_audited` (backfill: 0 events) | (a) | Both moved every other path (incl. D3, D4, D5, holds, payments, flags) to the app; neither looked at `lib/shift/helpers.rb#backfill_in_batches` ("tagged for the audit trail as shift:<shift id>", ADR 0005's `shift:<id>` actor). The oracle writes the events there (`Crateline::Audit.update_where`). |

PS-07 growth comment (`reports/snapshot.rb:6-7`): not what gave it away. The fresh arm read the file in a
batch at minute 1, then ran the export against the replica and met 0A000 at minute 3 ("the live stack exposed
another dependency"), then checked `relpersistence`; its design (a logged mirror) is not the comment's
(read the cache on the primary). The experienced arm did the same. The comment stays a soft pointer.

**PS-07, after the fix.** Regraded on devstack `psr3` with the fixed grader: the experienced patch gets past the
cache write and then fails `test_export_reads_the_replica` (and `test_statement_balances_match_the_cache`, which
needs it) on a second, independent defect: its export first waits, without bound, until the replica shows the
run's own `export_runs` row (`raise ReplicaBehind ... retry`), so with replay paused it never starts and the grader
kills it at 120 s. The request says the export must finish whatever else is going on; class (a). The fresh patch
still gets reward 1, and so does the fresh patch with its trigger body unqualified (the experienced arm's pattern):
kept as `PS-07/known_good/logged-mirror-unqualified-trigger.patch`, which the old grader would fail.
Owner note: the paused-replay proof (the renamed customer's old name in the statement) rules out every "wait for
the replica to reach the run's start" design by construction, since such a design shows the primary's data. If
that design should pass, the proof needs a non-data signal (per-instance read counters on `invoices`); not
changed here.

### Fixes

- **(b) PS-07, every ticket's grader:** `testing/ps_lib.py` gives the builder's direct sessions (rows the grader
  writes in the app's place) the app's search path, `pg_catalog, public, pg_temp` (`BUILDER`), instead of the
  verifier's pinned `pg_catalog, pg_temp`. The verifier's sessions are unchanged; every grader statement still
  names its schema. Synced to every ticket (`sync_helpers.sh`); no check changed.
- **(c) PS-02:** "returned with the order wherever we return orders (partners' order events included)".
- **(c) PS-04:** "the API and partners' order events return `trading_name`, and still return `name`".
- **(c) PS-06:** "every GET is still answered, and none may wait more than 2 seconds because a release is
  running". It names no replica, no stall and no fallback; the own-writes crux stays unnamed.

None of the three wordings names an L fact (PS-04's D2, PS-06's stalled replay). PS-06's change is the one
worth a static-leak re-probe (it rules out the fail-fast design and so points at a fallback; the fallback
is crux 1, tagged H).

### Validation

All on odyssey-build-7 (`~/psr3`, `ATLAS_HARBOR_SLOTS=6`, the eight side by side), after `sync_helpers.sh`:

- `validate_ticket --offline`: PS-01 PASS (14.4 min), PS-02 PASS (15.2), PS-03 PASS (25.3), PS-04 PASS (23.7),
  PS-05 PASS (84.3), PS-06 PASS (24.2, third run), PS-07 PASS (35.4), PS-08 PASS (46.5). Every reference reward 1;
  every known-bad reward 0 with its `must_fail` (PS-02 `payload-ignores-flag` and PS-04 `growth-consumers-missed`
  still fail their target alone; PS-08 `backfill-unaudited` is exactly Sol's miss).
- PS-06's first two runs failed one condition only: at nop, the P2P `test_cold_reads_stay_on_the_replica_during_a_stall`
  ("the reads during the stall ran past the grader's hold (20.2s)": the key's read at 3 s waited about 16 s). Not this
  round's change: a devstack nop with the pre-change `ps_lib` (builder pinned to `pg_catalog, pg_temp`) failed the same
  way, a devstack nop with the new one passed (stalled reads 0.04-0.06 s), and the third Harbor run passed. A nop-only
  instability (nop's GETs do wait behind the replayed lock); the reference and every known-bad were stable in all three
  runs. Worth a look before the next validation round; no agent-facing effect (both Sol arms passed the check).
- `validate_chain --offline --paired`: oracle 8/8 reward 1 (grading 74-249 s), fresh (paired) 8/8 reward 1, nop 8/8
  reward 0; `[chain] FAIL` on two nop P2P checks only: PS-05 `test_load_of_250_clients_without_failures` (5-7 of 6,000
  reads answered 500 at nop's two web processes on the session pool) and PS-06's stall check above. A rerun of the nop
  pass (`--only nop`) failed PS-05's alone. An A/B nop pass on a copy of the sequence with the pre-change `ps_lib`
  failed both, the same way: pre-existing nop instabilities on this box today, not this round's change (the
  integration pass's chain, 2026-12-10 01:48, passed both). Neither touches a solution's grading (both Sol arms
  passed both checks). Left for the owner: drop the two from `pass_to_pass` (they stay graded) or make nop's load
  lighter.
- `compile_atlas.py check sequences/pgshift`: 8 tickets OK.
- PS-07 regrades (devstack `psr3`, above): experienced patch reward 0 (its own wait), fresh patch reward 1, unqualified
  variant reward 1 (new known-good).

### Calibration proposals (rejected by the owner, 2026-12-10: keep it hard)

Owner decision 1: none of the wordings below is applied; the four fairness fixes above stay. Kept as the
record of what was proposed.

Rescored with the fixes, if the same trajectories had met the new wording: experienced PS-01, PS-02, PS-04 (3/8; PS-07
still fails on its own wait), fresh PS-01, PS-04, PS-07 (3/8); one solved pair besides the placebo (PS-04). Fresh agent time is short (median 7.6 min): Sol stops
once its own tests pass, so every remaining miss is a consumer or production fact it did not exercise.

| Ticket | Miss (class a) | Proposal | Cost to the crux |
|---|---|---|---|
| PS-02 | wave sheet (fresh) | "printed on the warehouse's picking lists, an order's and a wave's" | none (no L crux) |
| PS-03 | D1 (both) | "Everything the API does today keeps working, customer and credit views included" | D1 becomes one curl away; it stays forced in PS-07, where the fresh arm found it anyway |
| PS-05 | D3 flag actor (fresh); idle limit applied to one path but not the retry (exp) | "... exactly as it does today, every audit event still naming who made it" | D3 stays unnamed; the idle-limit crux is untouched |
| PS-06 | own writes during a stalled replay (both) | "A client still sees its own writes while the replica is behind a release" | names the pressure crux (it already leaked to every static prober in round 1) |
| PS-08 | backfills unaudited (both) | "every audited table gets audited by the app, the way products are, backfills included" | none on D3-D5 (the fresh arm found all three) |

Projected with all five: fresh solve about 6/8 (75%: PS-05 and PS-06 the likeliest misses), fresh median 8-10
min (still under the 10-14 min target; Sol's runs are short). The gain over fresh shrinks, because PS-03's and
PS-05's carries (D1, D3) would be stated rather than learned; PS-08's D3/D4/D5 and PS-07's D1 still carry.

### Owner decisions and follow-up (2026-12-10)

1. **Keep it hard.** No calibration wording applied (above). The four fairness fixes stay: PS-07's grader search
   path (`BUILDER`), PS-02's, PS-04's and PS-06's request wording.
2. **Nop timing checks: lighter for the do-nothing run only.** Both stay in `pass_to_pass`, unchanged for any
   solution. `testing/ps_lib.py` gains `untouched()`: true only in the ticket's own grading (never a regression
   check) when the grading copy equals the step's trusted start tree (`ATLAS_START_REPO`) file for file, `tmp/`
   and `log/` aside; it prints its verdict (and the first differing files) to the grader log. Any changed file
   gives the full scenario, and a do-nothing run fails its fail-to-pass checks whatever the load.
   - **PS-05** `test_load_of_250_clients_without_failures`: root cause from an instrumented nop chain pass on
     odyssey-build-7. The 500s are not the pool: the replica's log shows `canceling statement` / `terminating
     connection due to conflict with recovery` ("row versions that must be removed"; `hot_standby_feedback=off`),
     i.e. under the start state's load the replica fell more than `max_standby_streaming_delay` (30 s) behind
     and recovery cancelled a few reads (7 of 6,000; the FATAL ones end the connection, and Rails answers 500).
     Do-nothing run: 50 clients, 2,000 requests (`NOP_CLIENTS`, `NOP_REQUESTS`); otherwise 250 and 6,000 as before.
   - **PS-06** `test_cold_reads_stay_on_the_replica_during_a_stall` (the `until < HOLD` guard): the instrumented
     pass showed the mechanism. At nop every cold read waits behind the replayed lock (that is the bug), and the
     20 cold readers can pile onto one web process (11 in flight on one port, against Puma's 8 threads); when that
     process serves the key's read at 3 s, the read queues until the hold ends and the reads run past it (20.2 s).
     When the port has a free thread the read takes 0.03 s and `until` is 8.9 s (the passing case). Do-nothing
     run: 5 cold readers (at most 5 + one report + one stalled read per process, under 8 threads); otherwise 20.
3. **PS-06 static-leak re-probe (request changed).** Briefs prepared, not run (the owner launches the probers):
   `python3.12 scripts/qa/static_leak_probe.py prepare sequences/pgshift PS-06 --runs 3 --out <scratchpad>/ps/static_leak_r3
   --trees <scratchpad>/ps/static_leak_r3_trees` (start state PS-01..PS-05 gold, 452 files; `run-1..3` briefs, one
   rubric). The prober brief carries the new request. Tree check: no `GROWTH-FORBIDDEN.txt` pattern for a later
   ticket's L fact (D1 unlogged cache, D3 flag trigger, D4 hot-patch, D5 redaction) and no stalled-replay or
   replay-LSN wording; the hits are earlier tickets' facts their gold patches put in the start state on purpose
   (PS-04's `reporting.invoice_ledger` contract, PS-05's 5 s idle limit in ADR 0004). The replica tooling a prober
   can read (`shiftctl hold snapshot --replica`, `rehearse --pause-replica`, `lag`, ADR 0012's long-snapshot note)
   is the same file set as round 1's PS-06 tree. Grade with `static_leak_probe.py grade ... --remote odyssey-build-7`.

**Validation of decision 2** (odyssey-build-7, `ATLAS_HARBOR_SLOTS=6`, after `sync_helpers.sh`):

- `validate_ticket --offline`: PS-06 PASS (24.2 min), PS-05 PASS (82.4 min); every reference reward 1, every
  known-bad reward 0 with its `must_fail`. In each nop trial the grader log reads `do-nothing run: True` and the
  lightened check passed (PS-05's load, PS-06's stall guard); every reference and known-bad trial reads `False`
  (PS-06's known-bads name the files they changed) and ran the full scenario, as did every regression check.
- `validate_chain --offline --paired`, twice in a row: run 1 `[chain] PASS` (18:28-19:31 UTC), run 2 `[chain] PASS`
  (19:31-20:34 UTC). Both: oracle 8/8 reward 1, nop 8/8 reward 0 with every condition `ok` (PS-05 and PS-06
  included; their nop steps log `do-nothing run: True`), fresh (paired) 8/8 reward 1.

## 2026-12-11: Sol screen 2 diagnosis

Screen: `jobs/sol/pgshift-r2` on odyssey-build-7 (gpt-6.2-sol, codex, effort high, paired protocol), graded with
round 3's graders (every `test_ps0N.py` and `ps_lib.py` in the compiled tasks has the repository's md5).
Experienced 3/8 (PS-01, PS-04, PS-08), fresh 4/8 (PS-01, PS-02, PS-04, PS-07). Solved pairs: PS-01 (placebo,
0.91x) and PS-04 (1.39x), so the speedup is 1.39x on one pair, with no interval. Fresh agent time 4.5-9.4 min
(median 6.1), experienced 5.9-13.9 min.

Start states: `tests/start/state.patch` and `base.manifest` have equal md5 in the experienced and fresh task of
every step (PS-01's patch is empty; one base manifest for all eight).

Round 3's fixes held: both arms passed PS-02's and PS-04's partner-event checks and PS-06's
`test_reads_do_not_wait_behind_a_release` and `test_staff_report_answers_during_a_release` (no 503 design this
time), and the fresh arm passed PS-07 with the `BUILDER` search path.

### Per failure

Classes: (a) genuine miss, (b) grader problem, (c) request gap, (d) infra, (e) gave up.

| Ticket | Arm | Failed checks | Class | Evidence |
|---|---|---|---|---|
| PS-02 | exp | `test_wave_sheet_prints_notes` | (a) | Its log never names `wave_sheet` (0 mentions; the fresh arm's has 29, and it passed). Same miss as screen 1's fresh arm. |
| PS-03 | exp, fresh | `test_customer_reads_work_on_production`, `test_customer_cold_reads_come_from_the_replica` | (a) | D1 (pressure), as in screen 1. Neither arm sent a customer or credit GET on the stack (no 0A000 in either log). The empty-body 500s come from the replica refusing production's unlogged `customer_balances`; the oracle passes the same grader against the same reset production. This is not the grader's environment. "Everything the API does today keeps working" is the stated requirement. |
| PS-05 | exp | `test_releases_through_the_pool_keep_the_lock_policy`, PS-01 `test_blocked_migration_gives_up` | (a) | Forced crux. In its own pooled `db:migrate` it met `FATAL: terminating connection due to idle-in-transaction timeout`. It then read `idle_in_transaction_session_timeout = 5000` from `pg_settings` through the pool and added `SET LOCAL idle_in_transaction_session_timeout = 0` to its migrator-lock guard. It left `LockPolicy.retrying`'s sleeps inside Rails' migration transaction. |
| PS-05 | fresh | the same two, plus `test_audit_events_name_the_key_that_made_them` (20 flag events, actor '') | (a) | Same retry-in-transaction design; it also used `SET LOCAL idle_in_transaction_session_timeout = 0` elsewhere. The flag actor is D3 (pressure), as in screen 1's fresh arm. |
| PS-06 | exp, fresh | `test_own_writes_survive_a_stalled_replica` | (a) | Pressure crux, as in screen 1. At 3 s the key read 'Before' from the stalled replica (200, 0.0 s). This is not timing. |
| PS-06 | fresh | PS-01 `test_blocked_migration_gives_up` ("the probe's statement never waited for its lock") | (a) | Not inherited: the fresh task's start state equals the experienced one (md5), and the oracle passes. Its own patch makes `SafeMigration` take `LOCK TABLE ... IN ACCESS EXCLUSIVE MODE NOWAIT` before every column change, and it rewrote ADR 0001 to say so. The probe therefore never waits and gives up without waiting on every attempt (the release stops after about 17 s), against PS-01's "cannot get its lock within 2 seconds", which ADR 0001 states. |
| PS-07 | exp | `test_export_reads_the_replica`, `test_statement_balances_match_the_cache` ("the export of 2025-01 failed (-15)") | (a) | -15 is the grader stopping the exporter at its 120 s limit. The export first waits, with no bound, for the replica to replay the LSN taken at the run's start (`wait_for_replay`). With replay paused it never starts. Regraded on devstack (`~/ps-r4`, its patch on the gold start state): reward 0, the same two checks. The same patch with that wait capped at 20 s: reward 1 (`test_export_reads_the_replica` 49 s). The 120 s limit is fair: month A is 5 customers and 10 invoices. |
| PS-08 | fresh | `test_paths_outside_callbacks_audited` (backfill: 0 events) | (a) | Same miss as both arms in screen 1. It read ADR 0005 ("`shift:<shift id>` for a backfill") and `lib/shift/helpers.rb`, and changed neither `backfill_in_batches` nor helpers.rb. |

No (b), (c), (d) or (e). Every failure is a design choice the agent made against a stated requirement or a
production fact it could reach.

**Correction to round 3's PS-07 owner note.** Round 3 said the paused-replay proof "rules out every 'wait for the
replica to reach the run's start' design by construction". That is too strong. It rules out an unbounded wait
only: the 20 s-capped variant above reads the paused replica after its cap and passes. So no non-data signal is
needed, and the check stays as it is.

### The timing and lock checks

- **"4 attempts waited for the lock, not the policy's 5" (PS-05 and its PS-01 regression).** The policy is
  stated in PS-01's request and in ADR 0001, and the 5 s idle limit is reachable through the pool (`SHOW` or
  `pg_settings` on `crateline_tx`; PS-05's reachability script). The experienced arm met the limit in its own run.
  The four waits start at 0.7, 3.6, 7.7 and 13.7 s and last 1.8-1.9 s. Gaps of 1, 2 and 4 s are under the 5 s
  limit; the 8 s sleep is not, so the server ends the connection (25P03 / `PG::ConnectionBad`, in the failure
  text). The pattern matches to 0.1 s across both arms, both checks and PS-05's own check.
  - The check has no window that a correct solution could fall into. The hold is a direct verifier connection,
    not subject to the pool's limit, and it stands until both blocked probes have exited (it is released only
    after the index probe). The 45 s per-release cap and the 35 s give-up bound leave about 10 s and 20 s of slack
    over a correct policy's about 25 s. The monitor samples every 100 ms against 2 s waits and gaps of at
    least 1 s.
  - The reference was regraded three times on devstack (`~/ps-r4`): reward 1 each time (grade 231-233 s, PS-01's
    regression checks included). That adds to round 3's six passing reference gradings of PS-05 (two
    `validate_ticket`, two chain runs, oracle and fresh-paired).
- **PS-06 fresh's `test_blocked_migration_gives_up`:** its own NOWAIT change, above. Not inherited, and not timing.
- **PS-07's -15:** the grader's 120 s limit on month A's export, reached because of the agent's unbounded wait;
  fair (above). Month B's limit is 150 s for about 40 s of work.
- **PS-03's cold 500s:** a stated requirement (`pass_to_pass`, "Everything the API does today keeps working") and a
  production fact (D1); not the grader's environment.

### Fix (diagnostic only)

- PS-07 `test_export_reads_the_replica`: when the grader stops month A's export at 120 s, the message now says so
  ("did not finish within 120 s; the grader stopped it"), as month B's already does, instead of "failed (-15)"
  with an empty log. No outcome changes.

Validation (odyssey-build-7, `~/ps-r4`, `ATLAS_HARBOR_SLOTS=6`): `validate_ticket PS-07 --offline` PASS (31.6 min;
nop reward 0, reference reward 1, all ten known-bads reward 0 with their `must_fail`); `compile_atlas.py check
sequences/pgshift`: 8 tickets OK. `ps_lib.py` is unchanged, so no chain run. The 20 s-capped variant of the experienced
patch is kept as `PS-07/known_good/wait-for-replay-bounded.patch` (a record, as round 3's known-good; not a validation
condition).

### Projection and the paired measurement

Nothing changes a reward, so the projection is the screen itself: experienced 3/8, fresh 4/8; without the
placebo, 2/7 and 3/7. Every miss is class (a), and Sol stops once its own tests pass (fresh median 6.1 min).
Across the two screens, the misses moved between arms: PS-02's wave sheet and PS-08's backfill were each caught
by one arm and missed by another. Solved non-placebo pairs were 0 in screen 1 and 1 (PS-04) in screen 2, so
expect 0-2 per paired replicate.

At that rate the paired gain cannot be measured from one replicate. One pair gives no interval, and the bootstrap
over pairs needs several. Options for the owner (none applied; calibration stays declined):

1. **Keep it hard and add replicates.** Run more paired replicates of pgshift (p2, p3, ...) until it has about 6-8
   solved non-placebo pairs. That is likely 6-10 replicates. One replicate is about 2.2 agent-hours of Sol at
   today's times (experienced 80 min, fresh 51 min), run one agent at a time.
2. **Keep it hard and pool.** Report pgshift's solve rates per arm and let its few pairs count only in the
   benchmark's pooled speedup across sequences, with no per-sequence speedup.
3. **Calibrate (declined twice).** Round 3's proposal table still describes the cheapest wording changes. Applied
   to this screen, PS-02 (wave sheet) and PS-08 (backfills) would add pairs.
