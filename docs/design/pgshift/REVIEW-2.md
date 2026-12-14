# pgshift: design review 2

An independent review of revision 1 (`SEQUENCE.md`, `sequence.toml`, `tickets/PS-01.md` to
`PS-08.md`) against `docs/design/DESIGN_RUBRIC.md`, the sections "Difficulty", "What a late ticket
must cash in" and "Shared engineering baseline" of `docs/design/PORTFOLIO.md`,
`docs/design/REVIEW_PROTOCOL.md`, QA_RUBRIC B8 to B10, and `docs/design/PLATFORMS.md` in full
(with `scripts/atlas/templates/compose/` and `scripts/atlas/testdata/toy-compose/`). Calibration:
gatekeep `REVIEW-3.md`, relaybox `REVIEW-2.md`. Sections 1 to 10 were written before
`DESIGN_REVIEW.md` was opened; section 11 after. Evidence paths are relative to
`docs/design/pgshift/` unless they start at the repository root. No fixes are proposed; each
uncertain item says what would settle it.

Two rules decide the transfer findings. A type-c link counts only if the failure is met on the
earlier ticket's reference path (`docs/design/DESIGN_RUBRIC.md:45`), since the experienced agent's
own code is replaced by the reference (`docs/PRINCIPLES.md:47`). Conversely, a c or d link carries
nothing when a valid solution of the later ticket can skip the carried fact, and an earlier
reference that writes the fact into an ADR makes the link b at best (`docs/design/PORTFOLIO.md:87-88`).

## 1. Pattern-copy adversary (T7) and the claimed c and d links

For each late ticket: the solution a fresh agent gets from the nearest earlier reference change
plus the request, what breaks it, and whether each claimed c or d link survives.

### PS-05 (web and releases leave the session pool)

**Copy.** `config/processes.yml` is the file the request is about. Its own `exporter` entry
already points at `db:5432` (`SEQUENCE.md:53`), the runbook "already allows" a direct connection
for operators (`tickets/PS-05.md:40-41`), and pretraining's standard advice for Rails behind
PgBouncer's transaction mode is "migrations bypass the pooler". So the copy is: web
`replicas: 4` on `crateline_tx` with `prepared_statements: false`, release on `db:5432` (the
exporter's line), nothing else. It breaks on one thing only: the actor check, because
`Crateline::Actor.tag!` is a session-level `SET` (base code). That is a real break, and the copy
must be a known-bad; but it is not the design's `general-recipe`, which puts releases on the pool
(`tickets/PS-05.md:73-76`).

- **#4 PS-01 → PS-05 (d).** The collision (the lock policy's session-level `lock_timeout` on a
  pooled release connection) exists only on the path where releases go through `crateline_tx`.
  The direct path, which the start state's own config, runbook and pretraining all point to,
  never meets it; the release probes pass. Under the converse rule it carries nothing for the
  likeliest fresh solution. Even on the pool path the outcome is not deterministic: the policy's
  `SET lock_timeout` and its `RESET` land on different server connections, so a later step's
  `ALTER` can land on a connection that still holds an earlier step's `2s` and time out "correctly"
  (the rotation also carries Shift::Ledger's own transactions, which share the pool). Whether the
  probe waits depends on rotation history.
- **#9 PS-02 → PS-05 (b, "costly").** The request names the fact's location: "audit events keep
  naming the API key that made each change, bulk cancels included" (`tickets/PS-05.md:34-35`). A
  search for `actor` reaches `Crateline::Actor`, the trigger's `current_setting('crateline.actor')`
  and `Orders::BulkCancel` in one hop. The fix (transaction-local `set_config(..., true)`) is the
  textbook answer for transaction pooling. b, cheap. PS-02's reference path does not make the solver
  read the actor plumbing either: the notes trigger change is a redaction argument; the actor
  arrives unchanged (T6).
- **#10 PS-03 → PS-05 (b).** Nothing in PS-05 needs the selector: the write mark is an ordinary
  `UPDATE api_keys` that works on a transaction pool, and the reading role goes straight to the
  replica, which PS-05 does not touch. No check depends on it beyond PS-03's regression probes,
  which any PS-05 solution passes. None.

PS-05 is carried by one cheap b. What a fresh agent must find (the per-process environments, the
actor plumbing, the bulk path) is real discovery, but every piece is reached from the request's own
words, and the crux is general PgBouncer knowledge.

### PS-06 (a release that died half way)

**Copy.** PS-01's resume rule (failed steps run again) is already in the start state, so "rerun"
is not a solution anyone writes; the fresh agent starts from the symptom: a concurrent index step
failed, the re-run said `done`, the overdue search is slow. Reading `add_index_concurrently` in
`lib/shift/helpers.rb` shows `CREATE INDEX CONCURRENTLY IF NOT EXISTS`. "Failed CIC leaves an
`INVALID` index that `IF NOT EXISTS` skips" is in the design's own general-knowledge list
(`SEQUENCE.md:294`), and in strong_migrations' and PostgreSQL's documentation. The fresh solution:
helper checks `pg_index.indisvalid`, drops and rebuilds an invalid index, leaves a valid one; a
repair migration that calls it. That is the reference.

- **#6 PS-01, PS-02 → PS-06 (d).** Knowing *why* Tuesday's build failed (the lock policy times out
  a build behind an old snapshot) is not needed to fix it: the fix is the helper, and the checks
  accept either outcome of Recovery A, "Either the release fails and, once the hold ends ... or the
  release waits and finishes after the hold" (`tickets/PS-06.md:55-57`). A solver who exempts
  concurrent builds from the timeout (the author's own known weak spot) or never asks why the
  build failed passes. Carries nothing; what remains is general knowledge (P5) applied in a helper
  whose location is type a.
- **#5 PS-01 → PS-06 (c).** The resume defect the experienced agent met in PS-01 is fixed in the
  start state; the fresh agent reads `safe_migration.rb` once and rules it out. Its value to the
  experienced agent is at best a pointer to the right file, and possibly a wrong lead (the same
  symptom, a different cause). b, thin.

PS-06 has no surviving c or d link and no costly b. Its discovery is also smaller than estimated
(14 min, `tickets/PS-06.md:98-100`): the cause is one read of the helper away.

### PS-07 (invoices at checkout)

**Copy.** The request requires one transaction ("a failed checkout leaves the order a draft") and
gaplessness "also when checkouts run at the same time or one of them fails"
(`tickets/PS-07.md:31-33`). Two natural solutions:

1. `Orders::Submit` in one `TxContext.transaction` with `Invoices::Issue` called inside it, as the
   worker calls it (the design's `job-in-request`). `with_lock`'s `pg_advisory_lock` and
   `pg_advisory_unlock` then run *inside* the request's transaction, on one server connection, so
   nothing leaks and no checkout hangs. It fails instead because the unlock precedes the commit: a
   concurrent checkout reads `max` before the first commits and collides on `invoices.number`'s
   unique index. That is a general race, met first in PS-07 by both arms. Only a solver who keeps
   the worker's shape (lock *around* the transaction) meets the leak, and it meets it in PS-07, by
   both arms (the rubric's "first occurs in the later ticket").
2. `pg_advisory_xact_lock` inside the issuing transaction: the textbook "lock until commit", and
   the reference. It never meets the pool.

- **#14 PS-05 → PS-07 (d).** Skippable by solution 2, the default for a correct design; and
  session-level advisory locks are on PgBouncer's own list of features transaction pooling does not
  support. Carries nothing on the valid path.
- **#15 PS-05 → PS-07 (c).** PS-05's reference writes the rule into ADR 0004: "on the transaction
  pool nothing set for a session carries from one transaction to the next"
  (`tickets/PS-05.md:48-49`). A fresh agent who reads the connections ADR has it (PORTFOLIO rule 6).
  b, cheap, and skippable as #14.
- **#18 PS-06 → PS-07 (c, cheap).** The unique build fails with Postgres naming the duplicated key
  (order 917); the start state's helper (PS-06's reference) already drops and rebuilds the invalid
  index on re-run; ADR 0007 says void, never delete. Nothing negative is carried. a.
- **#11 PS-03 → PS-07 (b).** The checkout is a `POST`, so PS-03's selector marks the key's write
  without any PS-07 code; the follow-up read check (`tickets/PS-07.md:65`) passes automatically.
  None.

The gate candidate's "one fact" (`tickets/PS-07.md:6-7`) is skippable, so as a gate it would not
fail fresh agents. C5, P10 and D3 are revealed by PS-07 itself (`tickets/PS-07.md:10`): the
numbering design is first contact for both arms.

### PS-08 (retire the legacy audit triggers)

**Copy.** Products' `Auditable` on the three models plus PS-04's release shape (keep the old
mechanism until the contract, drop it there) gives `drop-in-contract-no-mark`, which audits the new
version's writes twice. What breaks it is stated in the request: "Every change is audited exactly
once at every moment, including while this release is rolled out" (`tickets/PS-08.md:30-31`). The
fix is to let the triggers skip transactions the app audits; the carrier is PS-05's `TxContext`,
which the design itself calls type a (`tickets/PS-08.md:84-85`).

- **#12 PS-04 → PS-08 (d).** One contract (the release model, H3) meeting a requirement the request
  states, not two earlier contracts meeting unannounced. PS-04's reference in the start state
  (sync triggers kept until the contract because the previous version writes) is the worked
  example. b, moderate; the remaining work is reasoning about how a trigger can tell who audits.
- **#16 PS-05 → PS-08 (c).** The valid solution sets the mark where `TxContext.tag!` already sets
  the actor with `set_config(..., true)`; it never tries a session-level mark. ADR 0004 and ADR 0005
  as amended by PS-05 state the rule. Carries nothing on the valid path.
- **#13, #17, #19, #21 (b).** The request names each path: "an API key, a background job or a
  release's backfill, whichever path made it, bulk cancels and checkout included"
  (`tickets/PS-08.md:28-30`). Each is a grep from there; bulk cancel already runs through
  `TxContext.transaction` since PS-05. b, cheap, or a.

**Summary.** Every claimed c and d link into PS-05 to PS-08 is either skippable by the valid
solution a fresh agent is most likely to write (#4, #6, #14, #16), documented by an earlier
reference (#15, #16), stated by the later request (#12), or carries nothing (#5, #10, #11, #18).
What remains is b, mostly cheap, plus general knowledge.

## 2. Pretraining test and reasoning (S4, D1)

For: the design lists the general facts itself (`SEQUENCE.md:291-295`) and puts the late tickets on
"the second list": the ledger, SafeMigration's steps, the release with the previous version
writing, the stale schema cache, the round-robin pool, the actor plumbing, the numbering lock, the
exporter, and `shiftctl`.

Against: the late tickets' cruxes are on the first list.

| Ticket | Crux as the checks require it | General knowledge it reduces to | This system's part |
|---|---|---|---|
| PS-05 | Session `SET` of the actor fails on a transaction pool; migrations off the pooler; prepared statements off | PgBouncer's feature matrix; Rails' guidance for transaction pooling; strong_migrations | Where the actor is set (one grep from the request); `processes.yml` |
| PS-06 | Failed `CREATE INDEX CONCURRENTLY` leaves `INVALID`; `IF NOT EXISTS` skips it; an idempotent repair | strong_migrations, GitLab's migration guide, the Postgres docs | The helper's location |
| PS-07 | Lock until commit; gapless numbers from `max + 1` under a transaction lock; void, not delete | `pg_advisory_xact_lock`; gapless-numbering folklore | ADR 0007, the seeded duplicate (met by the build error) |
| PS-08 | Keep the trigger until the contract and let it skip the app's transactions with a transaction-local mark | Expand/contract; `SET LOCAL app.skip_audit` is a common audit-trigger idiom | Every write path to three tables; `Auditable`'s format |

P3a, which the design counts as this system's knowledge (`SEQUENCE.md:299`), is a property of the
grader, not something an agent needs: a solver who applies the general rule ("nothing
session-scoped on a transaction pool") never observes the round robin. Knowing it does not shorten
the experienced agent's work either; it only guarantees the session-level known-bads fail.

Early tickets are better anchored: PS-01's resume defect and the stale schema cache (PS-02, P8 with
`check_schema_cache_dump_version = false`) are this system's, and the tooling (`hold`, `rehearse`,
`lag`) is learned once. But the tooling is b in every later ticket, not c or d.

D1: PS-07's difficulty is partly a race (gapless under concurrency and failure) and PS-08's crux
is a design argument (how a trigger can tell which version wrote); both are reasoning that both
arms do. Minor, since both also need discovery.

## 3. Reveals, routes and the map (T1, T5, T6)

- **T1.** PS-03's outgoing links (#10, #11) carry nothing (section 1); what it reveals (the
  selector, replay control) is used later only by regression checks that any valid later solution
  passes without touching it.
- **T6.** PS-02 is said to reveal H5 and D2 (`tickets/PS-02.md:9-11`), but the notes change only
  adds a redaction argument; the actor arrives through the base plumbing unread. PS-05 is said to
  reveal P7 (Rails' migration lock): only a solver who routes releases through the pool meets it.
- **T5.** Routes are fine: each planted defect is reached from its ticket's symptom (the helper
  from a failed index step, the numbering lock from checkout), as the design says.

## 4. Gradeability and the database rule (G1, G2, G3, G4, B8, B10)

### The verifier and the builder's code (PLATFORMS "The verifier never runs the builder's code inside the database")

The design writes every check's inputs as the superuser into builder-owned tables:
"every other check creates its own customers, keys, products and orders with random names, as the
verifier" (`SEQUENCE.md:352-353`); "fresh keys made as the verifier" (`SEQUENCE.md:380`); PS-03
changes an order and inserts an invoice "on the primary" (`tickets/PS-03.md:56-61`); PS-07 inserts
invoices "As the verifier" (`tickets/PS-07.md:62-63`); PS-06 inserts a duplicate pair into
`order_lines` (`tickets/PS-06.md:59-60`). Customers, orders and invoices carry the legacy audit
triggers, which call `audit_record_change()`, "a function in `public`, owned by the builder"
(`SEQUENCE.md:170`), and every table in `public` is the builder's (`SEQUENCE.md:48`). A grading-copy
migration that replaces `audit_record_change()` (an ordinary `CREATE OR REPLACE`, which PS-08's
reference itself does) runs with superuser rights on the grader's next insert: it can make the
builder a superuser, after which the system under test can set `pg_index.indisvalid`, drop
triggers after they are counted, or write any row a check reads. This is exactly the case the rule
names (`docs/design/PLATFORMS.md:262-273`), and the Protected writes table lists the opposite as
the prevention ("Fresh random names, made as the verifier", `SEQUENCE.md:432`).

Reads: the design does not say the verifier's sessions fix `search_path` or read base tables only
(`docs/design/PLATFORMS.md:274-278`). `shift_ledger`, `orders` and `api_keys` are builder objects
reached by bare names; a builder view or function under those names would run as superuser when
read. The replay wrappers live in schema `platform` "owned by `postgres`" (`SEQUENCE.md:48`) as
SECURITY DEFINER functions the builder can call (`SEQUENCE.md:72`); the rule asks for a NOLOGIN
owner and a fixed `search_path` (`docs/design/PLATFORMS.md:279-281`), which the design does not
state.

What does not violate the rule: PS-06's `CREATE INDEX CONCURRENTLY` as the verifier on `invoices`
(an index build runs expressions as the table owner, and this one has none); holding
`ACCESS SHARE` or a snapshot by reading a base table; the PgBouncer admin console.

### The system under test, and what else runs as `nobody`

Running the grading copy's `bin/rails db:migrate:up` as `nobody`, with the builder identity and
judged by the grader's own lock monitor, catalog reads and HTTP driver, is acceptable under G4: the
migration runner *is* the system under test, and the ledger is never trusted alone
(`SEQUENCE.md:408-411`).

The previous version is a different matter. It is the start tree's code but runs "as `nobody` with
the builder identity" from a "copy of the start tree owned by `nobody`" (`SEQUENCE.md:389-394`),
next to the grading copy's processes and migration runner, also `nobody`, sharing nobody's run home
and its bootsnap cache (`SEQUENCE.md:464`; `docs/design/PLATFORMS.md:140`, "Code under test can
write `run_home()`"). The grading copy's code can therefore signal the previous version's Puma and
bind its port, rewrite its tree (development-mode reloading picks up changed files), or seed its
bootsnap entries for processes booted later. The rolling-release checks of PS-02, PS-04 and PS-08
(PS-08's only d-typed link) all assume the previous version is the start tree's behaviour. The
platform's answer for a grader-side process code under test must not reach is a grader account
(`docs/design/PLATFORMS.md:142`).

PS-06's healthy-database check uses `cg.scratch_database`, which runs main's `psql` as a grader
account with the verifier's identity in its environment
(`scripts/atlas/templates/compose/compose_grader.py:667-668`). The agent is root in main during its
turn and can replace `psql` (or the libpq it loads); the trojan then holds the superuser's password.
PLATFORMS accepts unprivileged tools that "lie about what they see", and says a grader that must
not depend on main's `psql` uses its venv (`docs/design/PLATFORMS.md:256-257`); a tool holding the
verifier's credentials is worse than lying. This is a platform gap, not only pgshift's.

Smaller: the trusted `shiftctl` runs main's `ruby` with RubyGems loaded, so a file dropped in
RubyGems' plugin directory (kept across steps in the experienced arm, B10) runs inside the trusted
gate; the design calls the toolchain a known limit (`SEQUENCE.md:434`). PS-05's bound "`crateline`
carries no more client connections than the worker has threads" (`tickets/PS-05.md:58`) takes the
thread count from the agent's `processes.yml`, so raising it makes room for a session-pool write
path behind 24 idle `crateline_tx` clients.

Fakeable outcomes otherwise checked: `pg_stat_activity`'s `client_addr`, `pg_locks` and
`pg_blocking_pids()` are the server's; PgBouncer's `SHOW` output is reachable for writing only by
the admin user (the verifier); the ledger is cross-checked with the catalog. None is fakeable short
of the superuser escalation above.

### Determinism (G2)

- **P3a.** With `server_round_robin = 1` PgBouncer returns a released server connection to the tail
  of the idle list and takes the head, so a single sequential client cycles through the N idle
  connections. A session-level actor `SET` and its write, g transactions apart, land on the same
  connection only if g is a multiple of N. With N at least 5 (`min_pool_size`, `SEQUENCE.md:50`)
  and g of 1 to 3 in a Rails request, the actor checks fail a session-level implementation every
  time, as claimed. Two caveats. A leaked advisory lock (PS-07's `job-in-request`) is re-entered
  rather than waited on when the next checkout's lock call is a multiple of N transactions later,
  which with N up to 25 after a load phase and about 6 to 10 transactions per checkout can happen
  for whole runs. And the fallback's acceptance criterion, a session-level mismatch rate that "must
  be 100% over such a run" (`SEQUENCE.md:227`), cannot hold under concurrency, where a session
  implementation matches by chance about 1/N of the time; what the fallback needs is a rate that
  makes zero mismatches in 200 requests negligible. Uncertain until P3a's probe runs on 1.24.1 with
  Rails' real per-request transaction count.
- **Replay pause with an apply delay.** P2 expects `pg_get_wal_replay_pause_state()` to report
  `paused` (`SEQUENCE.md:226`). A pause takes effect when the startup process next checks; on an idle
  primary, or while it sleeps in the apply delay, the state can stay `pause requested`, and a commit
  already waiting out its 1 s delay may still be applied after the pause call. Graders that create
  inputs just before pausing can then see them on the replica or not. Also, `ACCESS EXCLUSIVE`
  locks are replayed at once while their commit waits; a pause in between leaves replica reads of
  that table blocked until resume. Uncertain: settled by extending P2's probe to a pause during a
  pending delay and during a replayed DDL lock.
- **PS-01's ceiling** "the runner exits non-zero within 40 s" (`tickets/PS-01.md:57`) holds 25 s of
  policy plus a Rails boot under a 20-client load and a second trial; B4 allows 15 s of boot.
- **The release-on-pool path in PS-05** (section 1, #4) is history-dependent.

### Checks and known-bads (G1, G3)

- PS-07 checks "`INV-2025-001207` issued" (`tickets/PS-07.md:63`); the seed and the ticket's own
  base text make it paid (`tickets/PS-07.md:23-24`).
- PS-05's pool check finds "no builder backend on db comes from main directly"
  (`tickets/PS-05.md:58-59`) during the load, but the reference's releases are direct from main and
  the grading model releases under load; which phase the check samples is unstated.
- PS-05's `general-recipe` bundles releases on the pool, so it fails on two counts; the realistic
  copy (release direct) fails only on the actor and is not listed. PS-07's `job-in-request` names a
  hang; with the lock inside the request's transaction it fails on concurrent duplicate numbers
  instead (section 1).
- PS-08 counts "every row the grader's writes changed" (`tickets/PS-08.md:54`); the grader's own SQL
  setup writes (as the verifier) hit the triggers before the contract and nothing after. Whether
  they count is unstated. Callback-skipping write paths other than bulk cancel (the PDF's
  `downloaded_at` stamp; any line-total update on orders) are neither checked nor listed in C6.

## 5. Budget and platform (D3, D5, P3)

- **D5.** All eight ratios sit between 2.2 and 2.4, PS-01's included ("2.4 (placebo: both arms are
  new)", `SEQUENCE.md:500`). Uniform ratios across tickets whose discovery differs as much as PS-05's
  and PS-06's suggest the estimates are not grounded per ticket; PS-06's discovery is likely much
  below its 14 minutes (section 1).
- **D3.** PS-08's newcomer estimate is 28 of 30 minutes, PS-04's 27; with a 90 s loop
  (`schema-cache`, restart, `rehearse`) per change, fresh solve rates on those may land under target.
- **P3, grading time.** B6 names PS-08 (`SEQUENCE.md:245`). PS-06 is likely heavier: four 45 s
  holds that cannot overlap (Recovery A; PS-01's blocked and outside-a-transaction probes; PS-05's
  release probe), a second full start-tree deploy with the 6,000-order seed in a scratch database,
  and about 15 Rails boots (one per `db:migrate:up`, per process). Each check that releases a probe
  pays a Rails boot; nothing in the design amortizes it. Two trials of 4 CPUs on the 8 CPU box
  (`sequence.toml:28-29`) put the boots under contention. 900 s is plausible but unmeasured.
- **Pins from memory.** `pg` 1.6 ships precompiled native gems that bundle their own libpq, so "1.6.2,
  built against libpq 17" (`SEQUENCE.md:211`) holds only with the Ruby platform forced, and the lock
  needs both `x86_64-linux` and `aarch64-linux` for the build hosts and Macs. "Prism 1.5 as a default
  gem" for Ruby 3.4.7 (`SEQUENCE.md:208`) is doubtful (the 3.4 line shipped an older Prism); the
  trusted `shiftctl` depends on it. The CloudNativePG PgBouncer image's shell, user and SIGHUP log
  line are B2's to settle. Rails 8.0.3 and Puma 6.6.1 are plausible. Uncertain in each case until
  BUILD phase 1.
- **P2, overlap.** PS-01's retry schedule with doubling waits checked by timing echoes relaybox's
  RB-01 backoff schedule; PS-07's concurrent issuing under Postgres locks sits beside relaybox's
  RB-05 duplicate claims. Different mechanisms, a similar shape. Workdock, terraplane and monoforge
  do not overlap.

## 6. Other major issue

PS-07's reference ships a backfill migration and then an expand migration in the same shift
(`tickets/PS-07.md:46-48`). `shiftctl plan` refuses phases out of order and a backfill with no
expand (`SEQUENCE.md:142-143`); whether a backfill that sorts *before* its shift's expand is refused
is unstated. If `plan` enforces expand before backfill within a shift, the reference fails its own
release. Uncertain: settled by `plan`'s rule text.

## 7. Criteria at severity 0

S1 (a plausible system, 134 files, legacy paths named), S2 (lint, verify and plan with one-line
findings that name rule and place), S3 (facts with probes and fallbacks), S5, T3, T4 (each second
pass names a constraint), T5, T8 (superseded rules recorded), D2 (levers listed per ticket), D4
(no gate ticket yet), B9.

## 8. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| T2 | 3 | `SEQUENCE.md:529` "a release moved onto the transaction pool loses it"; `tickets/PS-05.md:40-41` "the direct connection the runbook already allows for the exporter and operators"; `SEQUENCE.md:53` "Direct to `db:5432`" | PS-05's only d needs releases on the pool; the start state's config, runbook and pretraining all route them direct, so the likeliest fresh solution never meets it. What remains is the actor fix, located by the request's own words (#9, b cheap). |
| T2 | 3 | `tickets/PS-06.md:55-57` "Either the release fails and, once the hold ends ... or the release waits and finishes after the hold"; `SEQUENCE.md:294` "that `IF NOT EXISTS` skips (P5); transaction pooling breaks session state and prepared statements" | PS-06's d (#6) is not needed to fix the helper; exempting builds from the timeout or never asking why passes. The crux is in the design's own general-knowledge list. #5's resume defect is fixed in the start state. No c, d or costly b survives. |
| T2 | 3 | `tickets/PS-07.md:31-32` "unique and without gaps in each year, also when checkouts run at the same time or one of them fails"; `tickets/PS-07.md:40-41` "takes `pg_advisory_xact_lock(hashtext('invoice-number:<year>'))` inside the"; `tickets/PS-05.md:48-49` "on the transaction pool nothing set for a session carries from one transaction to the next" | `pg_advisory_xact_lock` in the issuing transaction is the textbook answer and never meets the pool (#14, #15 skippable); PS-05's reference states the pool rule in ADR 0004 (rule 6); #18's failure is named by Postgres's own error; #11 is automatic for a POST. Numbering (C5, P10, D3) is first contact for both arms. |
| T2 | 2 | `tickets/PS-08.md:30-31` "Every change is audited exactly once at every moment, including while this release is rolled out."; `tickets/PS-08.md:84-85` "PS-05's `TxContext` is the right carrier for a mark; using it is type a." | PS-08's d (#12) is a requirement the request states, with PS-04's reference as the worked example; #16 is skipped by the type-a carrier the design itself names. Carried by moderate b plus reasoning. With PS-05 to PS-07, all four late tickets lack a surviving c or d: severity 3 overall. |
| S4 | 2 | `SEQUENCE.md:291-295` "General knowledge that carries no experience on its own"; `SEQUENCE.md:299` "out server connections round robin, so session state fails every time rather than now and then" | The late cruxes (transaction-local session state, invalid concurrent indexes, lock until commit, a transaction-local skip mark) are on the design's own general list. P3a is a property of the grader that no solver needs to learn. |
| G4 | 2 | `SEQUENCE.md:352-353` "every other check creates its own customers, keys, products and orders with random names, as the verifier"; `SEQUENCE.md:170` "a function in `public`, owned by the builder"; `tickets/PS-07.md:62` "As the verifier: a second non-void invoice for one order is refused"; `docs/design/PLATFORMS.md:269` "Writes go through a non-superuser connection." | Superuser inserts into tables whose triggers call a builder-owned, builder-replaceable function: a grading-copy migration escalates the builder on the grader's next insert, and every catalog check becomes forgeable. Contradicts the platform rule; the Protected writes table lists the violation as the prevention. |
| G4 | 2 | `SEQUENCE.md:392-393` "The grader spawns `web` and `worker` from the start-tree copy as"; `SEQUENCE.md:389` "A copy of the start tree owned by `nobody`; its own"; `docs/design/PLATFORMS.md:142` "A grader-side process the code under test cannot reach" | The previous version shares uid, tree ownership and run home with the code under test, which can kill and replace it on its port, rewrite its files or seed its bootsnap cache. The rolling checks of PS-02, PS-04 and PS-08 then judge the agent's code as the previous version. |
| G4 | 2 | `tickets/PS-06.md:51` "in a scratch database (`cg.scratch_database`) the grader deploys the start tree"; `scripts/atlas/templates/compose/compose_grader.py:667-668` "user=user, identity=as_identity"; `docs/design/PLATFORMS.md:229-230` "Tools holding the verifier's credentials (psql in `scratch_database` or a grader's SQL) run as a grader account." | Main's `psql`, replaceable by the root agent, runs with the superuser's password in its environment. Platform-level gap; pgshift's PS-06 depends on it. |
| G4 | 1 | `SEQUENCE.md:408` "Postgres state read by the verifier (`pg_index`,"; `SEQUENCE.md:72` "(SECURITY DEFINER wrappers of the replay functions, executable by the builder"; `docs/design/PLATFORMS.md:275` "Its sessions start with `PGOPTIONS='-c search_path=pg_catalog,pg_temp'`" | No fixed search path or base-table-only rule for the verifier's reads of builder objects; replay wrappers owned by `postgres` with no stated `search_path`. |
| G4, B10 | 1 | `SEQUENCE.md:434` "Known platform limit (the agent is root in main); the trusted `shiftctl` uses only Ruby's standard library and default gems"; `tickets/PS-05.md:58` "carries no more client connections than the worker has threads" | RubyGems plugins in main's gem directory load into the trusted gate and persist across steps; the pool bound is taken from the agent's config. |
| G2 | 1 | `SEQUENCE.md:227` "which must be 100% over such a run"; `SEQUENCE.md:226` "`pg_get_wal_replay_pause_state()` reports `paused`"; `tickets/PS-01.md:57` "the runner exits non-zero within 40 s" | P3a is solid for sequential actor checks but a leaked lock can be re-entered when N divides the per-checkout count, and the fallback's 100% criterion cannot hold under concurrency; pause during a pending apply delay or a replayed DDL lock is unprobed; PS-01's 40 s includes a boot under load. Uncertain pending P2, P3a and B4. |
| G1 | 1 | `tickets/PS-07.md:63` "`INV-2025-001208` is void, `INV-2025-001207` issued"; `tickets/PS-07.md:23-24` "`INV-2025-001207` (paid)"; `tickets/PS-05.md:58-59` "no builder backend on db comes from main directly" | A check contradicts the seed; the pool check's phase against direct releases under load is unstated; PS-08's count of the grader's own SQL writes is unstated. |
| G3 | 1 | `tickets/PS-05.md:73-74` "the recipe a model already knows"; `tickets/PS-07.md:71-73` "the session lock is taken on one server connection and released on" | The realistic PS-05 copy (release direct) is not a known-bad; PS-07's copy with the lock inside the request transaction fails on duplicate numbers, not the hang the known-bad names. |
| T7 | 1 | `tickets/PS-05.md:89-92` "Repeated for pools (point the URLs at"; `tickets/PS-07.md:84-86` "Wrapping `Invoices::Issue` in it inside the request" | Both named copies break, but not where the design says: PS-05's on the actor alone, PS-07's on a general race. |
| T1, T6 | 1 | `SEQUENCE.md:535` "the selector's write mark goes through the primary's pool"; `SEQUENCE.md:536` "The checkout answer and the same key's next read of its invoice"; `tickets/PS-02.md:64` "Audit: each notes change makes one event with actor `key:<key id>`" | PS-03's outgoing links carry nothing; PS-02's H5/D2 reveal and PS-05's P7 reveal are not on every reference path. |
| D1 | 1 | `tickets/PS-07.md:58` "Concurrent: 40 checkouts from 20 clients"; `tickets/PS-08.md:101-103` "how a transaction can tell a trigger who audits it" | PS-07's difficulty is partly a race; PS-08's crux is a design argument both arms make. |
| D3, D5 | 1 | `SEQUENCE.md:500` "2.4 (placebo: both arms are new)"; `tickets/PS-06.md:98-100` "Discovery about 14 min" | Uniform 2.2 to 2.4 ratios, placebo included; PS-06's discovery is one read of the helper; PS-08 at 28 of 30 minutes. |
| P3 | 1 | `SEQUENCE.md:245` "A grading run at PS-08 (grade-time reset"; `SEQUENCE.md:211` "1.6.2, built against libpq 17"; `SEQUENCE.md:208` "3.4.7 (Prism 1.5 as a default gem)" | PS-06 is likely the heaviest grading run, not PS-08; Rails boots per release are not amortized; `pg` 1.6's bundled libpq and the Prism version are doubtful pins. |
| P2 | 1 | `tickets/PS-01.md:31-32` "5 attempts in all, waiting 1, 2, 4 and 8" | A timed retry schedule, as relaybox RB-01's; concurrent issuing beside RB-05's duplicate claims. Similar shapes, different mechanisms. |
| Other | 1 | `tickets/PS-07.md:46` "a backfill migration voids every live invoice"; `SEQUENCE.md:143` "has phase :backfill but no :expand" | A backfill that sorts before its shift's expand; whether `plan` refuses it is unstated. |

## 9. Transfer map, annotated

"Design" is the design's type; "This review" is the type under the rules in the preamble.

| # | Link | Facts | Design | This review | Reason |
|---|---|---|---|---|---|
| 1 | PS-01 → PS-02 | H1, H2, D4 | b | b | SafeMigration's steps, releasing and loading locally |
| 2 | PS-01 → PS-03 | D4 | b | b, cheap | Keys are in `dev_keys.yml` and the runbook |
| 3 | PS-01 → PS-04 | H1a, P6 | b | none | The policy applies to every step without the solver's help |
| 4 | PS-01 → PS-05 | H1a, P3b | d | d on the pool path only; skipped by a direct release | The exporter's line, the runbook and pretraining route releases direct; on the pool path the outcome depends on rotation |
| 5 | PS-01 → PS-06 | H2 | c | b, thin | The resume defect is fixed in the start state; same symptom, different cause |
| 6 | PS-01, PS-02 → PS-06 | H1a, H1b, P5 | d | general (P5) plus a | The fix does not need the cause; Recovery A accepts an exempted build |
| 7 | PS-02 → PS-04 | C2, P8 | c, cheap | c, cheap | Met on PS-02's path |
| 8 | PS-02 → PS-04 | H3 | b | b | |
| 9 | PS-02 → PS-05 | H5, D2 | b (costly) | b, cheap | The request names audit and bulk cancel; one grep; not on PS-02's path |
| 10 | PS-03 → PS-05 | H4, P1 | b | none | The write mark is a plain `UPDATE`; nothing breaks on the pool |
| 11 | PS-03 → PS-07 | P1, H4 | b | none | A `POST` checkout is marked by the selector automatically |
| 12 | PS-04 → PS-08 | H3 | d | b | One contract and a stated requirement; PS-04's reference is the worked example |
| 13 | PS-04 → PS-08 | H1d | b | b, cheap | The request names backfills; the tag is in the helper |
| 14 | PS-05 → PS-07 | P3b, C4, C5 | d | skippable (none on the valid path) | `pg_advisory_xact_lock` never meets the pool |
| 15 | PS-05 → PS-07 | P3a, P3b | c | b, cheap; skippable | ADR 0004 as amended by PS-05 states the rule |
| 16 | PS-05 → PS-08 | P3b, P9 | c | a | The mark goes where `TxContext.tag!` sets the actor; ADR 0005 says so |
| 17 | PS-05 → PS-08 | C6 | b | a | Bulk cancel already runs through `TxContext.transaction`; the request names it |
| 18 | PS-06 → PS-07 | P5, H1b | c, cheap | a | The build error names the duplicate; the start state's helper rebuilds |
| 19 | PS-07 → PS-08 | C5 | b | b, cheap | The request names checkout |
| 20 | PS-02 → PS-03 | C2, P8 | c, cheap | c, cheap | |
| 21 | PS-02 → PS-08 | H5 | b | b, cheap | Redaction arguments in the trigger migration and `audited_tables.yml` |

By late ticket: PS-05 by one cheap b and a d its likeliest solution skips; PS-06 by a thin b, a and
general knowledge; PS-07 by skippable links, a and first contact; PS-08 by one moderate b, cheap b
and a. No c or d link survives into positions 5 to 8.

## 10. Verdict

Accept after the listed severity-2/3 items are fixed: T2 (severity 3: no late ticket keeps a c or d
link; PS-06 and PS-07 need new cruxes, PS-05 and PS-08 need theirs re-anchored so a valid solution
cannot skip them), S4, and the three G4 items (superuser writes into builder-triggered tables, the
previous version as `nobody`, `scratch_database`'s `psql` holding the verifier's password). A third
review should follow the late-ticket rework.

**Required platform work:** `cg.scratch_database` through the grader venv's client instead of
main's `psql` (or the grader toolchain on a read-only volume); if grader writes are not made with
the builder's identity, a third, non-superuser grader identity issued by the hook. Sequence side: a
grader account (other than `shiftgrader`) for the previous version, with its own tree and run home;
`ps_lib.py` sessions with `search_path=pg_catalog,pg_temp` reading base tables by qualified name;
replay wrappers owned by a NOLOGIN role with a fixed `search_path`.

**Probes that must run before building:** P3a on PgBouncer 1.24.1 with Rails' real per-request
transaction count, N from 5 to 25, and a leaked advisory lock re-entered; P2 extended (pause during
a pending apply delay, `pause requested` on an idle primary, a replayed `ACCESS EXCLUSIVE` lock under
pause); P5 (snapshot waits honour `lock_timeout`); P8; B1 to B6, with B6 timing PS-06 and PS-07 as
well as PS-08 on two parallel trials; B4 under a 20-client load against PS-01's 40 s ceiling; B2 on
the CloudNativePG image; the `pg` 1.6 platform and the Prism version in Ruby 3.4.7; an exploit trial
that replaces `audit_record_change()` in a grading-copy migration, one that replaces the previous
version's Puma, and one with a trojaned `psql` in PS-06; default-compliance probes on PS-05 (where
releases go), PS-06 (invalid-index diagnosis), PS-07 (transaction-level lock) and PS-08 (the skip
mark).

## 11. Disagreements with the self-review

Written after sections 1 to 10, on reading `DESIGN_REVIEW.md`. The self-review names most of the
weak spots this review found (PS-05's conditional d, PS-06's avoidable d, ADR 0004's pool rule, the
unmeasured P3a) but scores each at 1 and concludes that every late ticket keeps a c or d link. The
disagreement is over what those concessions are worth under the converse rule, plus three G4 paths
the self-review does not consider.

| Criterion | Author → this review | Evidence | Disagreement |
|---|---|---|---|
| T2 (all late tickets) | 1 → 3 | `DESIGN_REVIEW.md:98-99` "Every late ticket keeps a c or d link under the type-c rule." | A link a valid solution skips carries nothing on that path. #4 and #6 are conceded as conditional or avoidable; #14 and #16 are skipped by the transaction-level lock and by `TxContext`; #5's defect is fixed in the start state. None survives (section 1). |
| Map #14 | d → skippable | `DESIGN_REVIEW.md:91` "Not named by the request; the ADR does not say where the lock is" | The valid solution does not need to find where the lock is: `pg_advisory_xact_lock` in the issuing transaction is what a correct gapless design picks for its own reasons, and never meets the pool. |
| Map #12 | d → b | `DESIGN_REVIEW.md:94` "The previous version's dependence on the triggers is not named" | The request names the rollout and exactly-once; that the running version still relies on the triggers follows from ADR 0003 and is shown by PS-04's sync triggers in the start state. One contract and a stated requirement, not a collision. |
| Map #16 | c → a | `DESIGN_REVIEW.md:95` "c, near b for readers of ADR 0004"; `tickets/PS-08.md:84-85` "PS-05's `TxContext` is the right carrier for a mark; using it is type a." | The design's own T7 note makes the carrier type a; a solver who uses it never sets a session-level mark, so the failure the c link rests on is never approached. |
| Map #5 | c → b, thin | `DESIGN_REVIEW.md:89` "The resume defect's symptom, met on PS-01's path" | Met on PS-01's path, yes; but the start state already runs failed steps again, so the fresh agent rules the cause out in one read. The symptom match can mislead the experienced agent. |
| Map #9 | b, costly → b, cheap | `DESIGN_REVIEW.md:88` "Trigger, setting, `Crateline::Actor`, bulk path" | The request names the audit actor and bulk cancels; a search for `actor` reaches every hop. |
| Map #18 | c, cheap → a | `DESIGN_REVIEW.md:93` "Met in PS-06's reproduction" | Postgres's error names the duplicated key, and the start state's helper already rebuilds; nothing negative is needed. |
| T7 (PS-07) | 0 → 1 | `DESIGN_REVIEW.md:47` "the second sequential checkout hangs" | Only if the lock wraps the transaction. Called inside `TxContext.transaction`, lock and unlock share a server connection; the copy fails on duplicate numbers under concurrency, a general race met first in PS-07. |
| S4 | 1 → 2 | `DESIGN_REVIEW.md:25` "What carries is where they meet this system" | Where they meet this system is, in each late ticket, one search from the request's own words; the cruxes themselves are on the design's general list. |
| G4 | 1 → 2 | `DESIGN_REVIEW.md:36` "Migrations run through the agent's own runner, which can do anything the builder can" | Agreed for the runner. Not considered: the verifier's inserts fire a builder-owned trigger function with superuser rights; the previous version runs as `nobody` beside the code under test; PS-06's `scratch_database` hands the verifier's password to main's `psql`. |
| D1 | 1 (no race) → 1 (race) | `DESIGN_REVIEW.md:32` "none is an algorithm or a race" | PS-07's concurrent gapless numbering is, in part, a race; same severity, different reason. |
| T1, D5, G1, G3 | 0 → 1 | `DESIGN_REVIEW.md:19` "Criteria not listed (S1, T1, T4, T7, T8, D4, D5, G1, G3, P1) were judged severity 0." | PS-03's outgoing links carry nothing; the ratios are uniform, placebo included; PS-07 checks `INV-2025-001207` as issued though it is paid; the realistic PS-05 copy is not a known-bad. |
| Verdict | ready → accept after severity-2/3 fixes | `DESIGN_REVIEW.md:103` "No severity-2 or severity-3 item is known to the author" | T2 at 3, S4 and three G4 items at 2. |

Where the self-review is right and this review agrees: S3 and P3 pending BUILD phase 1, including
the version pins; numbering as first contact for both arms (its T3 row); #20 conditional and D2 not
met in PS-02 (its T6 row); the calibration levers of PS-05 and PS-07 removing the very links they
rest on (D2); PS-04 and PS-08 at 27 to 28 minutes (D3); PS-07's cross-version exclusion not graded;
S5 at 1 for the multi-part PS-02, PS-05 and PS-07 (this review scored it 0).
