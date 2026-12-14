# pgshift: design review 3

An independent re-review of revision 2 (`SEQUENCE.md` with "Probes to run before building",
`sequence.toml`, `tickets/PS-01.md` to `PS-08.md`) after `REVIEW-2.md`, against
`docs/design/DESIGN_RUBRIC.md`, `docs/PRINCIPLES.md`, the sections "Difficulty", "What a late
ticket must cash in" and "Shared engineering baseline" of `docs/design/PORTFOLIO.md`,
`docs/design/REVIEW_PROTOCOL.md`, QA_RUBRIC B8 to B10, and `docs/design/PLATFORMS.md` ("Privileges:
what the grader trusts" in full) with `scripts/atlas/templates/compose/`. Calibration: gatekeep
`REVIEW-3.md`. Sections 1 to 9 were written before `DESIGN_REVIEW.md` (the author's "Response to
REVIEW-2") was opened; section 10 was written after. Evidence paths are relative to
`docs/design/pgshift/` unless they start at the repository root. No fixes are proposed; each
uncertain item says what would settle it.

Two rules decide the transfer findings. A type-c link counts only if the failure is met while
solving the earlier ticket on its reference path (`docs/design/DESIGN_RUBRIC.md:45`), since the
experienced agent's own code is replaced by the reference. Conversely, a c or d link carries nothing
when a valid solution of the later ticket can skip the carried fact, when the later ticket's start
state shows the fact in the code a solver must open anyway, or when an earlier request stated it
outright (then it was never negative knowledge).

## 1. REVIEW-2's items

| Item (REVIEW-2) | Status | Evidence | Why |
|---|---|---|---|
| T2 (3), PS-05: the direct release skips the only d | Fixed | `tickets/PS-05.md:29` "The platform team is closing the primary to direct connections from app hosts and is"; `tickets/PS-05.md:62` "no builder backend on `db` comes from main's address"; `tickets/PS-05.md:86` "`release-direct`: releases on `db:5432`: their backends come from main's address." | Releases must now go through `crateline_tx`, so the lock policy's session-level path meets the pool on every valid path. New problem: the address check as written also sees the grader's own builder sessions (section 3). |
| T2 (3), PS-06: crux one read of the helper away | Replaced, not fixed in substance | `tickets/PS-06.md:54` "why a database lock cannot do it here"; `SEQUENCE.md:315` "PS-06 why no database lock can cover a migration here" | The new PS-06 (a doubled release) rests its d on a claim that does not hold on a transaction pool, and its c on a failure not every PS-05 solver meets (section 2). |
| T2 (3), PS-07: lock until commit skips the pool | Replaced, not fixed in substance | `tickets/PS-02.md:47` "In the first migration, `redact_in_audit :orders, :notes` (the column's `audit:redact`"; `tickets/PS-07.md:72` "The likeliest fresh result, and the pattern copy (below)." | The new PS-07 (notes into their own table) has one d, and the start state shows its fact in the migration that created the column being moved (section 2). |
| T2 (2), PS-08: d stated by the request; c skipped by `TxContext` | Partly | `tickets/PS-08.md:27-28` "every audited table gets audited by the app, the way products are"; `tickets/PS-04.md:27` "Our releases are rolling, so the version running now keeps" | The request no longer states exactly-once during the rollout, and the design now calls the mark type a. But the new c from PS-04 was stated in PS-04's request, and the new c from PS-03 is a grep of `TxContext.transaction` (section 2). |
| S4 (2): late cruxes general; P3a counted as the system's | Partly | `SEQUENCE.md:303` "General knowledge that carries no experience on its own: P4, P6, P7,"; `SEQUENCE.md:313` "P3a is the graders' determinism, not something a solver needs" | The general list is now candid and P3a is reclassified. The late cruxes are still general; what carries is where they apply, which is cheap to locate for PS-06 and PS-07 (section 4). |
| G4 (2): superuser inserts fire builder triggers | Fixed | `SEQUENCE.md:387-388` "every row a grader writes goes through the builder's identity"; `SEQUENCE.md:462-465` "The grader's writes fire it as the builder" | Inputs are written as the builder; the escalation trial is listed. New: the reads side (a builder table replaced by a view) and builder code altering grader inputs (section 3). |
| G4 (2): previous version as `nobody` | Fixed, one residue | `SEQUENCE.md:457` "Its own account (`shiftprev`), tree and run home (0700) and cache"; `SEQUENCE.md:417` "Before each phase it checks that their processes are alive and run as uid 2302." | Signals, ports, tree and cache are out of the code under test's reach. Residue: the previous version boots from main's gems and a seed cache in `/opt`, both root-writable during the agent's turn (section 3). |
| G4 (2): `scratch_database` hands main's `psql` the verifier's password | Fixed | `SEQUENCE.md:442` "No check uses a scratch database." | Removed with the old PS-06. |
| G4 (1): no fixed search path; wrappers owned by `postgres` | Fixed | `SEQUENCE.md:390` "in sessions started with `PGOPTIONS='-c search_path=pg_catalog,pg_temp'`, and calls only built-in"; `SEQUENCE.md:74` "`SECURITY DEFINER` with `SET search_path = pg_catalog, pg_temp`, every object" | As PLATFORMS asks. |
| G4, B10 (1): RubyGems plugins in the trusted gate; pool bound from the agent's config | Fixed | `SEQUENCE.md:258` "with RubyGems disabled no plugin in main's gem directory loads"; `tickets/PS-05.md:61` "`crateline` carries at most 2 client connections (the start tree's worker threads);" | Both closed. The bound now conflicts with the previous version's web on `crateline` if sampled during the rollout (section 3). |
| G2 (1): P3a fallback at 100%; pause state; PS-01's 40 s | Partly | `SEQUENCE.md:240` "(probe target: at least 150 of 200)"; `tickets/PS-01.md:60` "the runner exits non-zero within 35 s of its first lock wait" | The fallback rate and PS-01's ceiling are fixed; the pause cases and P3a are in the probe list, not yet run. P3a under load is not (section 3). |
| G1 (1): seed contradiction; pool-check phase; grader writes in PS-08 counts | Partly | `tickets/PS-08.md:48-49` "The grader's setup writes go through the builder identity with"; `tickets/PS-05.md:59-60` "during the load and during every probe release" | PS-07's seed check left with PS-07; PS-08 states how grader writes are counted; PS-05's check phase is still unstated. |
| G3 (1): realistic PS-05 copy not a known-bad | Fixed | `tickets/PS-05.md:86` "`release-direct`: releases on `db:5432`" | Listed. |
| T7 (1): copies break elsewhere than claimed | Fixed for PS-05; new for PS-06, PS-07 | `tickets/PS-05.md:93-97` "Repeated for pools (point the URLs at" | PS-05's copy now breaks where the design says. PS-07's named copy is not the nearest change (section 2). |
| T1, T6 (1): PS-03's outgoing links empty; PS-02 and PS-05 reveals off path | Partly | `tickets/PS-03.md:94-95` "The PDF stamp, a write made during a GET, to PS-05"; `tickets/PS-05.md:9` "Reveals: P3b to P3d and P7 (by failing" | PS-03 now feeds the PDF path forward. PS-05's P3d and P7 are still met only by solvers who do not turn Rails' lock off pre-emptively. |
| D1 (1): PS-07 a race; PS-08 a design argument | Partly | `tickets/PS-08.md:103-104` "how a transaction can tell a trigger who audits it" | The race left with PS-07; PS-08's argument stays, and PS-06's lease design is new reasoning both arms do. |
| D3, D5 (1): uniform ratios; PS-08 at 28 minutes | Partly | `tickets/PS-08.md:106` "New to the system about 28; knows it about 12." | Ratios now range 1.9 to 2.6 and follow discovery shares; four tickets still sit at 27 to 28 of 30 minutes. |
| P3 (1): grading time; pins from memory | Partly | `SEQUENCE.md:259` "A grading run under 900 s, two trials in parallel on the 8 CPU box"; `SEQUENCE.md:661-663` "the Prism version Ruby 3.4.7 bundles, and the vendored copy for the trusted" | B6 now times PS-05 to PS-08; the pins moved to the probe list. Unmeasured. |
| P2 (1): PS-01's timed schedule beside relaybox RB-01 | Unchanged | `tickets/PS-01.md:34-35` "5 attempts in all, waiting 1, 2, 4 and 8" | Still a similar shape; PS-06 adds a second (section 5). |
| Other (1): PS-07's backfill sorted before its expand | Gone | `tickets/PS-07.md:36` "Shift `0027-order-notes-table`. Expand: `create_table :order_notes`" | The ticket was replaced; the new one orders expand, backfill, contract. |

## 2. Pattern-copy adversary (T7) and the claimed links, PS-05 to PS-08

### PS-05 (web and releases on the transaction pool)

**Copy.** The nearest change is PS-03's connection configuration. Repeated for pools: web
`replicas: 4` and release on `crateline_tx`, `prepared_statements: false`, `advisory_locks: false`.
This is the design's `general-recipe`. It breaks on two things the request does not name: the
policy's session-level `lock_timeout` for steps outside a transaction (PS-01's reference) and the
session-level actor (base). The direct-release shortcut is now refused by the request and by the
address check. The T7 note is accurate.

- **#7 PS-01 → PS-05 (d).** Survives. A valid solution cannot skip it: lock safety is checked through
  the pool, the release must use `crateline_tx`, and the only ways to make a no-transaction step give
  up on this pool put the setting and the statement in one server-side transaction (the reference's
  short transactions, or one multi-statement query), which needs knowing the path exists. Cost to a
  fresh agent: the standard transaction-pooling audit (search the tree for session `SET`, advisory
  locks, `PREPARE`, `LISTEN`, temporary tables) finds `SET lock_timeout` in `lib/shift/lock_policy.rb`
  in the same search that finds the actor. A careful fresh agent pays one grep plus the reasoning
  about concurrent builds; a careless one fails. The link's value is more rescue than saved work.
  Uncertain: settled by how often fresh screening runs run that audit.
- **#8 PS-03 → PS-05 (c).** Met on PS-03's path, but not by failing: PS-03's request names the stamp
  ("Writes still go to the primary, including the `downloaded_at` stamp"), so it was never negative
  knowledge. In PS-05's start state the stamp is `update_column` inside `connected_to(role:
  :writing)` with `ReadRouting.mark_write!` beside it, and the base API description says the GET
  stamps with `update_column` (`SEQUENCE.md:62-63`). A careful fresh agent fixing the actor per
  transaction searches for writes that skip callbacks (`update_all`, `update_column`,
  `update_columns`), the usual Rails audit, and finds all three paths. What the experienced arm does
  carry is awareness that one GET writes on another connection than the request's; for a solver who
  tags a per-request transaction that is a real collision with PS-03's routing (the
  `actor-per-request-transaction` known-bad). Type b, moderate; d only on that route.
  "The likeliest result once the actor is found" (`actor-on-saves-only`) is unprobed.
- **#9 PS-02 → PS-05 (b).** Now a real b: the request no longer mentions the audit trail, only
  "everything else must keep working exactly as it does today".

PS-05 keeps one d that a valid solution cannot skip. Its weakness is cost, not existence.

### PS-06 (a release that ran twice), reviewed from scratch

**Copy.** The house's way to serialize work across processes is `Crateline::Locks.with_lock` (C5),
used by numbering and the exporter. Wrapping the runner in it is `house-lock-helper`, which breaks
on PS-05's pool. The design's named copies (Rails' lock back on, trusting the resume rule) are
reverts rather than copies, but the real copy is listed, so T7 holds. One description is off: with
the lock leaked on server connection X, runner B's `pg_advisory_lock` re-enters only when it lands
on X; elsewhere it blocks for good. It fails either way, mostly by hanging, not by "not held back".

- **#10 PS-05 → PS-06 (c).** Three problems. First, `advisory_locks: false` beside
  `prepared_statements: false` is the standard recipe for Rails on a transaction pool; a PS-05
  solver who knows it never sees `ConcurrentMigrationError`, so the failure is not on every
  reference path (T6). Second, PS-06's start state shows the switch and its comment in
  `config/database.yml`, and the reason is the same general rule that rules out `with_lock`. Third,
  the link pays only when the fresh agent's first fix is a session-level lock, which a model that
  knows PgBouncer does not try. b, cheap.
- **#11 PS-01, PS-05 → PS-06 (d).** Its premise, "no transaction-scoped lock can cover a migration"
  (`tickets/PS-06.md:99-101`), does not hold. A runner can open its own client connection, `BEGIN`,
  take `pg_advisory_xact_lock` (or lock a row), and keep that transaction open while the migration
  runs on Rails' connection. On a transaction pool an open transaction keeps its server connection
  until it ends, so the lock holds for the whole release; it never meets PS-01's step modes; an idle
  `READ COMMITTED` transaction holds no snapshot, so concurrent builds do not wait for it; and a
  killed runner's client disconnect ends the transaction. Uncertain only in the last step (PgBouncer
  closing a server connection whose client left mid-transaction), settled by a probe through
  `crateline_tx`. So the d is skippable by a valid database-lock design, and the reference's ADR 0002
  ("why a database lock cannot do it here", `tickets/PS-06.md:54`) would record a false rule in the
  start state of PS-07 and PS-08. Understanding the ledger's per-attempt upsert is not needed for
  any fix: the request already describes the symptom.
- **#12 PS-02 → PS-06 (b).** The incident text points at the helper ("step 2 (an index) `done` under
  the second runner while the first was still building it"), and P5 is on the design's own general
  list. b, cheap.

What remains is general: no session lock on a transaction pool; a lease with expiry, or a lock held
in an open transaction; drop an `INVALID` index before rebuilding. The system's part (one runner per
version, booting the app; where Rails reads `schema_migrations`; the railtie) is b. No c or d
survives.

Realism: retried deploy pipelines and pods that each run migrations at start are common; the
incident is plausible. Orphans (T3): none; the release runner, ledger and helper were touched by
PS-01, PS-02 and PS-05. Second pass (T4): it repeats PS-01's shape and meets PS-05's pool, a
constraint added in between, though a general one.

**The latent fault (rule 5).** It sits in PS-05's reference (`config/database.yml`), passes PS-05's
grader, and PS-05 routed every solver through that file: it qualifies, and it is realistic. One
wrinkle: PS-05's request promises "everything else must keep working exactly as it does today", and
its reference silently drops release serialization. A diligent PS-05 solver who replaces the lock
does unrewarded work; an experienced agent who did so then carries PS-06's crux from work rather than
discovery. Minor.

The gate candidacy (`tickets/PS-06.md:6-7`) rests on "no session-level lock holds on the release
connection", which is PgBouncer's documented feature list, not a fact an earlier ticket reveals (D4).

### PS-07 (notes into their own table), reviewed from scratch

**Copy.** The design takes PS-04's shift plus `create_audit_trigger :order_notes` and says the copy
leaks notes. But the nearest earlier change for anything about notes is PS-02's own migration,
`..._add_notes_to_orders.rb`, which carries `redact_in_audit :orders, :notes` beside the
`add_column` (`tickets/PS-02.md:41-48`). A solver moving `orders.notes` searches `db/migrate` for
`notes` and opens it first. Copying its shape for the new table gives `redact_in_audit
:order_notes, :notes`. The claimed constraint does not break that copy. What does break a copy of
PS-04: `sync_columns` stays within one table (custom triggers with a recursion guard, general
trigger work), the readers (filter, picking list), and `ignored_columns` before the contract (in
PS-04's reference, a).

- **#13 PS-02, PS-04 → PS-07 (d).** "The marker lives on the column and nowhere else" is true of the
  docs and the registry, not of the start state's code: the change that made the column records it
  one line away. a.
- **#14 PS-04 → PS-07 (b).** The previous version writes notes during the rollout; ADR 0003 says so.
  b.
- **#15, #16.** b cheap; a.

T4: the shape PS-07 repeats is PS-04's; the constraint it is said to meet, PS-02's marker, predates
PS-04. The constraints added in between (PS-05's per-transaction actor, PS-06's lease) are met
without the solver's help: `OrderNote` saves are tagged by `ApplicationRecord`'s callback, and the
railtie takes the lease. Orphans: none. Realism: acceptable; a Postgres reader may note that TOAST
already stores 2,000-character values out of line, so only `SELECT orders.*` detoasting supports
"every order read ... carry them".

New problem: the request says nothing changes for "the readers of the audit trail", but after the
reference's contract a notes change is audited under `subject_table = 'order_notes'`, not under the
order, so `GET /audit_events` for an order stops listing notes changes. The check accepts "at least
one event" per change, so the reference passes; a solver who takes the request literally does extra
work for nothing.

### PS-08 (retire the legacy audit triggers)

**Copy.** Products' `Auditable` on the four models plus PS-04's drop in the contract is
`products-copy`. It double-audits the new version during the rollout and writes emails and notes in
clear. The T7 note is sound.

- **#17 PS-04 → PS-08 (c).** PS-04's request stated it: "Our releases are rolling, so the version
  running now keeps reading and writing `name` until it is stopped." Not learned by failing. In
  PS-08, "Release it the usual way" leads to ADR 0003. What remains is reasoning: the triggers stay
  until the contract and must skip this version's transactions. b, moderate.
- **#18 PS-02, PS-07 → PS-08 (d).** The marker is read in the body of `audit_record_change()`, the
  function being retired, which a solver must reproduce to keep "the same `changed` format as
  before". The request's "the way products are" is a fair lure; a solver who ports the function
  finds the marker, one who copies `Auditable` misses it. b, moderate.
- **#19 PS-03 → PS-08 (c).** In the start state the paths outside callbacks are exactly the callers
  of `TxContext.transaction` (PS-05's reference), the PDF stamp among them. One grep. a, or b cheap.
- **#20, #21.** a, as the design says.

No c or d survives, but the fresh agent must re-learn five tickets' worth of system (release model,
the function and its markers, `TxContext`, the paths outside callbacks, the backfill helper's tag).
Summed, that may be a large share of the budget, which the rubric accepts as costly b. Uncertain:
settled by the hint test.

**Summary.** PS-05 keeps a d a valid solution cannot skip (cheap for a careful fresh agent). PS-08 is
carried by moderate b in aggregate. PS-06 and PS-07 have no surviving c, d or costly b: PS-06's d
rests on a false premise and its c on a failure not every solver meets; PS-07's d is type a.

## 3. Grading (G1, G2, G4, B8, B10)

**Resolved since REVIEW-2:** inputs written as the builder; verifier sessions with a fixed search
path; replay wrappers owned by NOLOGIN `platform_owner`; the previous version under `shiftprev`;
no scratch database; the trusted `shiftctl` with RubyGems disabled; both exploit trials listed. The
escalation trial's reasoning holds: a replaced `audit_record_change()` fired by the grader's builder
writes runs with the builder's rights.

**The verifier's reads of builder relations.** The verifier reads `public.shift_ledger`,
`public.schema_migrations` and the app tables (`SEQUENCE.md:400`), all in schema `public`, owned by
the builder. A grading-copy migration can rename such a table and create a view under the old name
over it; a single-table view stays auto-updatable, so Rails and the ledger keep working. If the
view's `WHERE` clause calls a builder function, Postgres runs that function with the reader's rights
(PLATFORMS lists "a view body"), so the verifier's next qualified read runs it as superuser: `ALTER
ROLE builder SUPERUSER`, then every catalog fact is forgeable. The fixed search path does not help,
since the qualified name resolves to the view. The design lists views only as a shadowing risk with
"lying reads" as the harm (`SEQUENCE.md:453`), and its exploit trials cover writes. Whether
`ps_lib.py` checks `relkind` before reading is not stated. Uncertain: settled by an exploit trial
that swaps `shift_ledger` for such a view before PS-06's checks read it.

**Builder code and the grader's inputs.** Writing inputs as the builder stops escalation, not
alteration: a builder `BEFORE` trigger can drop or change a grader's row, and can recognize it by
`crateline.actor = 'grader'` or by any actor that is not `key:`, `job:` or `shift:`. PS-03's cold-read
check depends on a grader update to an order's `reference` actually landing on the primary. The
design does not say graders read their inputs back as the verifier. Minor: no single exploit found
passes PS-03 this way, since the same check also asserts that K's new order is absent from K2's read.

**The `grader` tag.** Rows with actor `grader` are left out of every count (`SEQUENCE.md:405`). The
code under test runs as the same role and can set that actor in its own transactions. Combined with
`products-copy`, a new version that sets `crateline.actor = 'grader'` in its transactions makes the
triggers' duplicate events invisible to PS-08's exactly-once count while `Auditable`'s events name
the key. The string lives in `tests/`, which the agent never sees, but it is guessable. An exploit
trial would settle it.

**The previous version's toolchain.** `shiftprev` boots main's Ruby with the gems in
`/usr/local/bundle` and a bootsnap cache seeded from `/opt/pgshift-grader/bootsnap`, all writable by
root during the agent's turn and kept between steps in the experienced arm. A modified gem makes the
"previous version" do what the agent wants, for example fill `trading_name` (PS-04's `no-sync`) or
write its own audit events (PS-08's `drop-in-expand`). PLATFORMS accepts this floor and offers a
read-only volume. The design closes the same hole for Prism (a vendored copy with a manifest) but not
for the previous version's gems. Where that manifest lives is not stated.

**PS-05's pool check.** "`crateline` carries at most 2 client connections" is sampled "during the
load and during every probe release". During the release and rollout the previous version (the start
tree, web on `crateline`, two processes of 8 threads) is serving (`SEQUENCE.md:421-422`). "No builder
backend on `db` comes from main's address" also matches the grader's own builder sessions (holds and
inputs) if they connect directly. The reference fails both readings unless the phase and the grader's
own backends are excluded; BUILD's reference check would catch it, so minor.

**Determinism under load.** P3a's guarantee needs more than one idle server connection
(`SEQUENCE.md:240`). Whether PS-05's probe releases overlap the 250-client load is not stated. Under
that load few connections are idle, so the policy's `SET` and the `ALTER` after it can share one and
`general-recipe` can pass a probe by chance. The P3a probe lists "after a load phase", not during one.

## 4. Pretraining test (S4)

General knowledge the late tickets still reduce to:

| Ticket | General | This system's |
|---|---|---|
| PS-05 | Transaction pooling loses session `SET`, session advisory locks and prepared statements; `set_config(..., true)` per transaction; `prepared_statements: false`, `advisory_locks: false`; concurrent builds cannot run in a transaction; `update_all` and `update_column` skip callbacks | The policy's session path (PS-01's reference); the PDF stamp's connection; `config/processes.yml` |
| PS-06 | `advisory_locks: false` leaves migrations unserialized; a lease with expiry and renewal, or a lock held in an open transaction; `IF NOT EXISTS` skips an `INVALID` or in-progress index | One runner per version; the railtie; the house `with_lock` as a lure |
| PS-07 | Expand, backfill, contract into a new table; two-way sync triggers with a depth guard; `ignored_columns` before a drop | `redact_in_audit` (visible in PS-02's migration) |
| PS-08 | Keep the old mechanism until the contract; a transaction-local flag that triggers read | The function body and its markers; the write paths; the backfill tag |

Earlier tickets lean on Rails guide material too (a custom `DatabaseSelector` context for API
clients, PS-03), but their house facts (the stale dump as configured, the resume defect) carry. The
design lists the general items itself (`SEQUENCE.md:303-316`); the remaining weakness is the cost of
locating where they apply, which is counted under T2.

## 5. Budget, probes and pins (D1, D3, D4, D5, P2, P3)

- **D3.** PS-04, PS-05 and PS-07 at 27 and PS-08 at 28 of 30 minutes for a newcomer, with a 90 s loop
  per change. Fresh solve rates on those may fall below the 80% core target; levers are listed.
- **D5.** The ratios now differ per ticket, but PS-06's 2.6 ("mostly discovery") and PS-07's 2.1 rest
  on links section 2 finds collapsed; their predicted ceilings are overstated.
- **D1.** PS-06's lease (expiry, renewal, a dead holder) and PS-08's "how a transaction can tell a
  trigger who audits it" are design reasoning both arms do.
- **D4.** PS-06's gate fact is general (section 2).
- **P3.** B6 is not run. PS-05's grading stacks a 6,000-request load, its own 45 s hold, PS-01's two
  45 s regression holds and a Rails boot per release, on 4 CPUs with a second trial beside it.
  Uncertain against 900 s.
- **Pins.** Postgres 17.12 is the digest toy-compose already pins
  (`scripts/atlas/testdata/toy-compose/environment/docker-compose.yaml:62`). Prism, `pg` 1.6's
  platform gems, Rails 8.0.3, Puma 6.6.1 and the CloudNativePG PgBouncer image are in the probe list.
  Nothing further.
- **P2.** PS-01's timed schedule still echoes relaybox RB-01; PS-06's "two runners do the work twice"
  sits beside relaybox's duplicate deliveries with several workers. The mechanisms differ.

Probes that must run before building, beyond the design's list (`SEQUENCE.md:638-670`, which covers
REVIEW-2's):

1. A transaction-level advisory lock held in an open transaction through `crateline_tx` by one
   client, a second client's attempt, then the first client killed: does the lock hold, and is it
   released at once? This settles PS-06's #11 and the ADR text its reference would write.
2. Exploit trials: a builder table the verifier reads replaced by a same-named view calling a builder
   function; a builder trigger that drops rows tagged `grader`; the `grader` tag set by the new
   version under `products-copy` in PS-08.
3. P3a during the 250-client load, with a probe release running, or a statement that probe releases
   never overlap the load.
4. The hint test (BUILD phase 5) on PS-06 and PS-07 specifically, and a with-repo screen of how often
   fresh PS-05 runs search for session state and for callback-skipping writes.

## 6. Criteria at severity 0

S1, S2 (lint, verify and plan name rule and place), S5, T3 (no orphans: the lease and `order_notes`
sit in subsystems PS-01, PS-02, PS-04 and PS-05 touched), T8 (superseded rules recorded), D2 (levers
per ticket), B9, P1.

## 7. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| T2, S3 (PS-06) | 2 | `tickets/PS-06.md:99-101` "so no transaction-scoped lock can cover a migration"; `tickets/PS-06.md:54` "why a database lock cannot do it here"; `tickets/PS-06.md:95` "PS-05's solver met `ConcurrentMigrationError` when it moved" | #11's premise is false on a transaction pool: a lock held in an open transaction on the runner's own connection covers the release. #10 is not on every PS-05 reference path, and pays only if the fresh agent tries a session lock, which the general PgBouncer rule already rules out. No c or d survives; the reference ADR would teach a false rule. |
| T2, T7 (PS-07) | 2 | `tickets/PS-02.md:47` "In the first migration, `redact_in_audit :orders, :notes`"; `tickets/PS-07.md:85` "The nearest earlier changes are PS-04's (data moved under the previous"; `tickets/PS-07.md:72` "The likeliest fresh result, and the pattern copy (below)." | The migration that created the column being moved carries its redaction one line away; copying it marks the new column. #13 is type a, and the named copy is not the nearest change. What remains is b and general trigger work. |
| G4 | 2 | `SEQUENCE.md:400` "(`public.shift_ledger`, `public.schema_migrations`, `audit.audit_events`, the app tables)"; `SEQUENCE.md:49` "schema `public` (app tables) owned by the builder"; `docs/design/PLATFORMS.md:263` "a view body or a non-`SECURITY DEFINER` function with the rights of the session that"; `SEQUENCE.md:453` "Builder objects that shadow what the verifier reads (functions, operators, views)" | A builder table replaced by a same-named view that calls a builder function runs that function as superuser on the verifier's qualified read. The search path does not stop it and no exploit trial covers it; whether `ps_lib.py` checks `relkind` is unstated. |
| T2 (PS-05) | 1 | `tickets/PS-01.md:46-47` "`SET lock_timeout = '2s'` on the release connection before it and `RESET lock_timeout` after it"; `tickets/PS-03.md:32` "Writes still go to the primary, including the `downloaded_at` stamp of"; `tickets/PS-05.md:104` "PS-03's solver met the PDF stamp as a write inside a GET" | #7 now survives (no valid solution skips it) but one search for session state finds it. #8 was stated in PS-03's request, so not negative knowledge, and a search for callback-skipping writes finds it: b moderate. |
| T2 (PS-08) | 1 | `tickets/PS-04.md:27` "Our releases are rolling, so the version running now keeps"; `tickets/PS-05.md:48` "`TxContext.transaction { }` opens a transaction and tags it."; `tickets/PS-08.md:95` "PS-03's solver met the PDF stamp as a write inside a GET; it is" | #17 was stated in PS-04's request; #19's paths are the callers of `TxContext.transaction`; #18's marker is in the function being retired. Aggregate b across five tickets may still be costly; uncertain until the hint test. |
| G4 | 1 | `SEQUENCE.md:405` "so its audit rows are left out of every"; `tickets/PS-08.md:48-49` "The grader's setup writes go through the builder identity with" | The exclusion tag is an actor value any builder session can set, and the code under test is the builder; with `products-copy` it hides the duplicate events. Builder triggers can also drop or alter grader inputs; reading inputs back is not stated. |
| G4, B10 | 1 | `SEQUENCE.md:459` "Known platform limit (the agent is root in main); the trusted `shiftctl` loads no gem but the vendored Prism, checked against a manifest"; `SEQUENCE.md:411` "by the grader account `shiftprev`), with its own bootsnap cache"; `docs/design/PLATFORMS.md:258-259` "A sequence can shrink this floor by keeping its grader toolchain on a read-only volume" | The previous version loads main's gems and a seed cache from `/opt`, writable by root and kept between steps; a modified gem lets `no-sync` or `drop-in-expand` pass. The design closed this for Prism only. |
| G1 | 1 | `tickets/PS-05.md:59-60` "during the load and during every probe release"; `SEQUENCE.md:421-422` "while the load driver runs against the previous version"; `tickets/PS-07.md:31-32` "Nothing changes for API clients, the warehouse or the readers of the audit trail" | PS-05: the previous version's web is on `crateline` during the release, and the grader's own builder sessions come from main; the sampled phase is unstated. PS-07: the reference moves notes events to `order_notes`, which changes what an order's audit listing shows; the check accepts "at least one event". |
| G2 | 1 | `SEQUENCE.md:240` "(a) when more than one server connection is idle"; `tickets/PS-05.md:57` "Load: 250 concurrent clients, 6,000 requests" | If probe releases overlap the load, few connections are idle and `general-recipe` can pass a probe by chance; the P3a probe does not cover it. |
| G3 | 1 | `tickets/PS-06.md:77` "so runner B is not held" | With the lock leaked on one server connection, B usually blocks for good and re-enters only on the holder's connection; it fails either way, mostly by hanging. |
| T4 | 1 | `SEQUENCE.md:607` "repeats PS-04's (data moved under the previous version) and meets PS-02's redaction marker" | PS-02 precedes PS-04; the constraints added in between (per-transaction actor, lease) are met automatically. |
| T5, T6 | 1 | `tickets/PS-05.md:34-35` "everything else must keep working exactly as it does today"; `tickets/PS-05.md:9` "Reveals: P3b to P3d and P7 (by failing" | The latent fault qualifies under rule 5 and is fair, but PS-05's reference breaks its own request's promise; P3d and P7 are met by failing only by solvers who do not turn the lock off from the standard recipe. |
| T1 | 1 | `tickets/PS-06.md:104` "The lease to PS-07 and PS-08 (a: their releases run under it)." | PS-06's only outgoing links are automatic; nothing later needs what it reveals. |
| S4 | 1 | `SEQUENCE.md:303` "General knowledge that carries no experience on its own: P4, P6, P7,"; `SEQUENCE.md:307` "a lease for mutual exclusion; a transaction-local flag that a trigger reads" | Late cruxes remain general (section 4); the design says so. The cost of locating them is counted under T2. |
| D4 | 1 | `tickets/PS-06.md:6` "its one fact is that no session-level lock holds" | PgBouncer's documented limits, not a fact an earlier ticket reveals; as a gate it would not fail fresh agents for want of it. |
| D1 | 1 | `tickets/PS-08.md:103-104` "how a transaction can tell a trigger who audits it"; `tickets/PS-06.md:113` "why a transaction lock cannot span a migration here" | Reasoning both arms do; PS-06's is also founded on the false premise above. |
| D3, D5 | 1 | `tickets/PS-08.md:106` "New to the system about 28; knows it about 12."; `tickets/PS-06.md:116` "New to the system about 26; knows it about 10." | Four tickets at 27 to 28 of 30 minutes; PS-06's and PS-07's ratios rest on collapsed links. |
| P3 | 1 | `SEQUENCE.md:259` "A grading run under 900 s, two trials in parallel on the 8 CPU box"; `sequence.toml:23` "verifier_timeout_sec = 900" | Unmeasured; PS-05 stacks a large load, several 45 s holds and a Rails boot per release. |
| P2 | 1 | `tickets/PS-06.md:28` "two runners applied Thursday's release at once"; `docs/design/PORTFOLIO.md:242` "Duplicate deliveries with several workers" | A similar shape to relaybox's, different mechanism; PS-01's schedule as before. |

## 8. Transfer map, annotated

"Design" is the design's type; "This review" the type under the rules in the preamble.

| # | Link | Facts | Design | This review | Reason |
|---|---|---|---|---|---|
| 1 | PS-01 → PS-02 | H1, H2, D4 | b | b | |
| 2 | PS-01 → PS-03 | D4 | b, cheap | b, cheap | |
| 3 | PS-02 → PS-03 | C2, P8 | c, cheap | c, cheap | Met on PS-02's path |
| 4 | PS-02 → PS-04 | C2, P8 | c, cheap | c, cheap | |
| 5 | PS-02 → PS-04 | H3 | b | b | |
| 6 | PS-01 → PS-04 | H1a, P6 | b, thin | none | The policy applies without the solver's help |
| 7 | PS-01 → PS-05 | H1a, P3b, P6 | d | d, cheap to find | Unskippable now; one search for session state finds it |
| 8 | PS-03 → PS-05 | H4, P1, C6 | c | b, moderate (d on the per-request-transaction route) | Stated in PS-03's request; a search for callback-skipping writes finds it |
| 9 | PS-02 → PS-05 | H5, D2 | b | b | The request no longer names the audit |
| 10 | PS-05 → PS-06 | P3b, P3d, P7 | c | b, cheap | Not met by solvers who turn the lock off pre-emptively; pays only against a session-lock first try |
| 11 | PS-01, PS-05 → PS-06 | H1a, H2 | d | skippable | A lock held in an open transaction covers the release |
| 12 | PS-02 → PS-06 | H1b | b | b, cheap | The incident text points at the helper; P5 general |
| 13 | PS-02, PS-04 → PS-07 | H5, H1c, H3 | d | a | `redact_in_audit` sits in the migration that made the column |
| 14 | PS-04 → PS-07 | H1c, H3 | b | b | |
| 15 | PS-02 → PS-07 | C1 | b | b, cheap | |
| 16 | PS-06 → PS-07 | lease | a | a | |
| 17 | PS-04 → PS-08 | H3 | c | b, moderate | Stated in PS-04's request; ADR 0003 |
| 18 | PS-02, PS-07 → PS-08 | H5 | d | b, moderate | The marker is in the function being retired |
| 19 | PS-03 → PS-08 | H4, C6 | c | a or b, cheap | The callers of `TxContext.transaction` |
| 20 | PS-05 → PS-08 | C6 | a, b | a | |
| 21 | PS-06 → PS-08 | lease | a | a | |

By late ticket: PS-05 by one d (cheap for a careful fresh agent) and a moderate b; PS-06 by cheap b
and general knowledge; PS-07 by a and b; PS-08 by moderate b, possibly costly in sum.

## 9. Verdict

Accept after the listed severity-2 items are fixed: T2 for PS-06 (its d rests on a false premise
that the reference would write into ADR 0002) and for PS-07 (its d is type a), and G4 for the
verifier's reads of builder-owned relations. No severity-3 item: half the late tickets keep a link a
valid solution cannot skip, and REVIEW-2's G4 items are closed.

## 10. Disagreements with the author's response

Written after sections 1 to 9, on reading `DESIGN_REVIEW.md`. The response fixes every REVIEW-2 item
it names, and this review agrees on PS-05's direct path, the builder-identity writes, `shiftprev`,
the dropped scratch database and the probe list. It also agrees with the author's severity-1 items
for S2 (H2 and H4 checked by behavior only), S3 pending probes, S5, D1, D3 and P3; this review had
S2 and S5 at 0 and does not contest the author's 1. The disagreements are over what the new late
links are worth, and over one read path the response treats as closed.

| Criterion | Author → this review | Evidence | Disagreement |
|---|---|---|---|
| T2 | 1 → 2 | `DESIGN_REVIEW.md:19` "Every late ticket now has a c or d link its valid solutions cannot skip."; `DESIGN_REVIEW.md:19` "a careful fresh agent finds PS-05's PDF path and PS-07's marker by reading, which is what makes them c and d rather than impossible" | A fact a careful fresh agent finds by reading one earlier reference change is type a by the rubric's own table, and by reading a few files type b. Being findable is not what makes a link c or d; having to fail first, or to combine contracts no single read shows, is. PS-06 and PS-07 keep no c or d (section 2). |
| Map #11 | d → skippable | `DESIGN_REVIEW.md:76` "Two runners overlap at a concurrent build; a transaction lock cannot span it"; `DESIGN_REVIEW.md:20` "why no database lock covers a migration here (PS-06)" | A transaction lock held in an open transaction on the runner's own client connection spans the whole release on a transaction pool, concurrent build included. The premise is false, and the reference would write it into ADR 0002. Uncertain only in the crash release, settled by the first probe of section 5. |
| Map #13 | d → a | `DESIGN_REVIEW.md:77` "No document lists redacted columns"; `DESIGN_REVIEW.md:66` "PS-04's move under the previous version, with every audit trigger made as in the start state" | No document does, but PS-02's migration, the one that created the column being moved, calls `redact_in_audit :orders, :notes`. The nearest copy for notes is that migration, and it carries the marker. |
| Map #10 | c → b, cheap | `DESIGN_REVIEW.md:75` "`ConcurrentMigrationError` on the first release through the pool"; `DESIGN_REVIEW.md:48` "PS-05 meets P7 on every path" | A PS-05 solver who sets `advisory_locks: false` with `prepared_statements: false` as the standard recipe never sees the error, so it is not met on every path. The switch and its comment are in the start state, and the link pays only against a session-lock first try. |
| Map #8, #19 | c → b (#8), a or b (#19) | `DESIGN_REVIEW.md:74` "`ReadOnlyError` on the PDF GET, and the stamp unseen by its own key" | PS-03's request names the `downloaded_at` stamp, so every PS-03 solver handled it without failing; it was never negative knowledge. In PS-05 a search for callback-skipping writes finds it; in PS-08 the callers of `TxContext.transaction` list it. |
| Map #17 | c → b | `DESIGN_REVIEW.md:78` "PS-04's parity check fails without sync triggers" | PS-04's request states that the running version keeps writing `name` until stopped. A solver need not fail to learn it, and PS-08's "Release it the usual way" leads to ADR 0003. |
| Map #18 | d → b | `DESIGN_REVIEW.md:79` "`Auditable` and ADR 0005 say nothing of markers" | `audit_record_change()` does: it reads the markers, and a solver keeping "the same `changed` format" must port that very function. A real lure, moderate b. |
| G4 | 1 → 2 | `DESIGN_REVIEW.md:27` "verifier reads are base tables and the catalog with a fixed search path"; `DESIGN_REVIEW.md:40` "tagged `grader` and left out of counts" | The base tables in `public` are the builder's, and a migration can put a same-named view in their place whose body runs as the superuser who reads it. The `grader` tag is an actor value the code under test can set as well. |
| G1 | 0 → 1 | `DESIGN_REVIEW.md:46` "PS-05 checks pools during the load and during every probe release, with releases on the pool" | During the release the previous version's web is on `crateline`, above the bound of 2, and the grader's own builder sessions come from main; PS-07's request promises audit readers no change while the reference moves notes events to `order_notes`. |
| T4, T5, T6, D4, D5 | 0 → 1 | `DESIGN_REVIEW.md:15` "Criteria not listed (S1, T1, T3, T4, T5, T6, T7, T8, D2, D4, D5, G1, G3, P1) were judged severity 0." | T4: PS-07's constraint predates the shape it repeats. T5/T6: PS-05's reference breaks its own request's promise; P7 is off path for the standard recipe. D4: PS-06's gate fact is general. D5: PS-06's and PS-07's ratios rest on collapsed links. |
| Verdict | ready → accept after severity-2 fixes | `DESIGN_REVIEW.md:84` "No severity-2 or severity-3 item is known to the author" | T2 for PS-06 and PS-07, and G4 for the verifier's reads of builder relations, at 2. |
