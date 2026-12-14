# duckhouse: design review 2

An independent review of `SEQUENCE.md`, `sequence.toml` and `tickets/DH-01.md` to `DH-08.md`
against `docs/design/DESIGN_RUBRIC.md`. Also read: `docs/PRINCIPLES.md`; the sections "Difficulty",
"What a late ticket must cash in" and "Shared engineering baseline" of `docs/design/PORTFOLIO.md`;
`docs/design/REVIEW_PROTOCOL.md`; the compose platform (`docs/design/PLATFORMS.md`,
`scripts/atlas/platforms.py`, `scripts/atlas/templates/compose/`,
`scripts/atlas/testdata/toy-compose/`). `DESIGN_REVIEW.md` was not opened until sections 1 to 10
were written. Evidence paths are relative to `docs/design/duckhouse/` unless they start at the
repository root. No fixes are proposed; each uncertain item says what would settle it. The compose
platform files (`test.sh`, the controller, `compose_grader.py`, toy-compose) changed while this
review was written; its platform claims were re-checked against the versions on disk at the end.

Two rules decide most of the transfer findings. Every ticket starts from the base plus the
*reference* changes of the earlier tickets (`docs/PRINCIPLES.md:47`), so the experienced agent
carries what it learned, not what it wrote; a type-c link counts only if the failure is met on
the earlier ticket's reference path (`docs/design/DESIGN_RUBRIC.md:45`). A data fact counts as
experience only if an earlier ticket made the agent meet it in data it had to process.

## 1. Pattern-copy adversary (T7)

For each late ticket: what a fresh agent gets by copying the nearest earlier reference change in
its start state, and the later constraint that breaks it.

- **DH-05.** Nearest changes: DH-01's declaration and staging of `subscription_events` (a
  `vendor_ts` column with clock `tallybird_local` and `ts` sentinels, converted as
  `to_utc_ts(clean_sentinel(...), 'tallybird_local')`; `tickets/DH-01.md:43-50`), DH-02's one
  delivery per document (latest `_drop_dt`, then `_batch_id`), DH-04's tombstone row for a voided
  document and its fact config, DH-01's board column read from a metric. Copy: `credit_notes`
  declared like `subscription_events` (the rollup the agent must read to retire it already tests
  `voided_at` against the sentinel); one delivery per `credit_note_id`; `int_revenue__credits`
  emitting a negative row in the UTC month of `issued_at_utc` (the only time H2 lets staging
  produce) and a tombstone when voided; a union into `int_revenue__lines` with the pinned
  `document_type` and `document_id`; the board from `mtr_net_revenue`; the export query moved to
  the finance mart with the month formatted; the legacy files and `DATA-311` deleted
  (`H1-exemption` names stale ones). One choice can break it: the fact's `unique_key`. Kept as
  `invoice_id` and filled from `applies_to_invoice` (or NULL) for credit notes, a nightly batch
  deletes an invoice's lines or re-inserts credit notes (C8, `shared-invoice-key`). That failure
  needs two document types, so it cannot occur in DH-04; both arms meet it here first, with ADR
  0007 ("key on the vendor's unit of correction") and the pinned `document_id` in front of them.
  The DH-01 traps break nothing: H2 requires `to_utc_ts` with the declared clock and
  `clean_sentinel` on a declared sentinel column (`SEQUENCE.md:168-169`), so `copy-legacy-credits`
  and `convert-before-clean` need an agent that ignores the gate or the rollup's own sentinel test.
  H5 needs no change: credits that move month become adjustments through the base close, as
  DH-02's corrections do (`tickets/DH-02.md:37`).
- **DH-06.** Nearest changes: `fct_revenue_lines` after DH-05 (`delete+insert`, single-column
  `unique_key = 'document_id'`, arrival filter, lookback; ADR 0007), DH-01's source, staging,
  metric, mart and exposure, DH-01's periods. Copy: `unique_key = 'event_id'`, grain
  `[event_id]`, events deduplicated on `event_id`, the metric registered like `mtr_mrr` with
  `exclude_internal`, the plan from the period covering the last qualifying event. What breaks it
  is D15 (ids per organization), first met here by both arms; a copy that declares grain
  `[event_id]` without first collapsing on it fails `dh_grain` at its first build, with the
  duplicate key named, for both arms alike. The constraints earlier tickets added (C8's filter and
  lookback, the periods' half-open UTC intervals, the registry) are what the copy reproduces.
  Staff, monitors and organization 0 (D13, D16) are new to both arms. Nothing carried breaks it.
- **DH-07.** Nearest change: DH-03's `is_internal = (is_test = 'Y' or segment = 'Internal')`
  moved into `dh_metric_filters` against the latest snapshot (`either-marker-now`). It fails the
  conversion checks, but what it breaks is the request's own sentence: an account counts as ours
  "exactly for the time the CRM marked it so" (`tickets/DH-07.md:26-27`), with every instant given
  (`tickets/DH-07.md:27-29`). A fresh agent who reads the request uses `dim_accounts__history`, a
  pinned interface built for exactly this, at the stated instants; the rest is reading five metric
  models. No fact outside the start state is needed.
- **DH-08.** Nearest change: DH-07's as-of join on the history (`merge-from-date`), which breaks
  the stated "for every period". The likelier copy edits `int_accounts__crosswalk` (where the
  request's symptom points) to map through history to survivors. That breaks two earlier
  contracts: the incremental facts store the account they were loaded with
  (`tickets/DH-08.md:18-19`), so on the night a merge arrives the nightly run keeps A where a
  rebuild has B (C8, DH-04); and unless the signed rows are mapped too, the per-account close books
  +X under B and -X under A (H5). T7 holds for DH-08.

## 2. Carried links against the type-c rule (T2)

The design's standard for c is "pays off on the runs where an agent without the carried fact makes
the mistake" (`SEQUENCE.md:562`); the rubric replaced that standard with the rule above. Tested
link by link:

| Claimed c | Met on the earlier reference path? | Where the start state has it |
|---|---|---|
| DH-02 → DH-04, D4 | No: the reference joins lines to the current revision; a per-line key is a wrong path, and fewer lines and voids are data met, not failures | the staging join (`tickets/DH-02.md:32-33`) and `tallybird.md` "how corrections arrive" (`tickets/DH-02.md:36`) |
| DH-01 → DH-05, D1 and D3 | No: `to_utc_ts` and `clean_sentinel` do the work and H2 enforces them | DH-01's and the base's Tallybird staging models |
| DH-04 → DH-05, C8 and P9 | No: needs two document types; DH-04 has one | ADR 0007; P9 is marked general (`SEQUENCE.md:370`) |
| DH-04 → DH-06, C8 and P9 | No: per-organization ids appear first in DH-06; DH-04's batch never holds duplicates, because DH-02's staging keeps one delivery (`tickets/DH-02.md:33`) | ADR 0007 and the fact's config |
| DH-03 → DH-07, D11 and D10 | Met as data (counts as experience), not as a failure | the expression (`tickets/DH-03.md:46`) and `rookbook.md` "the current internal marker" (`tickets/DH-03.md:53`) |
| DH-03 → DH-08, D9 | Met as data; DH-08 needs only the dimension's `merged` periods | the dimension; the request states "merges of merges" |
| DH-06 → DH-08, D15 | Met as data; the failure (dedupe after mapping) first occurs in DH-08 | the fact's grain `[org_id, event_id]` (`tickets/DH-06.md:49`) and `siskin.md`, which DH-06 rewrites |

The d links: DH-05's H5 holds through the base close unchanged; DH-06's is one pinned interface in
an as-of join the request specifies, with no second contract; DH-07's instants are in its request.
DH-08's two (H5's per-account adjustments, and C8, against attribution that changes after load)
each need two earlier contracts and hold.

One pattern runs through the whole map: each reference that reveals a data fact also writes it
down. DH-02 updates `tallybird.md`, DH-03 `rookbook.md`, DH-04 writes ADR 0007, DH-06 updates
`siskin.md`. The later tickets then name the same documents as their third calibration lever
(`tickets/DH-07.md:102-103`, `tickets/DH-04.md:103-104`), which the start state has already pulled.
The design's speciality, data facts, turns into start-state documentation one ticket later.

## 3. General knowledge, volume and the orphan (S4, D1, S5, T3)

**What reduces to general knowledge.** Given only the ticket text, a frontier model writes:

- DH-02: a header-to-line fan-out across revisions, fixed by joining lines to the current
  revision, dropping voids and keeping one delivery. Textbook. What is this system's: line ids
  regenerate (so a line-id dedupe changes nothing), a void revision keeps its amounts, re-sends
  land in their original partition. H5 needs nothing.
- DH-03: type-2 history from daily full snapshots (absence means deleted, compare the tracked
  attributes rather than `updated_at`, gaps and islands). The request states every period rule
  (`tickets/DH-03.md:31-39`). This system's: merges only on the last appearance, the September
  marker change, the Chicago clock (already in `dh_clocks`), no dbt snapshots (gated).
- DH-04: arrival filter, lookback and unique key, which the design concedes
  (`tickets/DH-04.md:90`); keying on the document and loading deletions as tombstones is ordinary
  dbt practice once one knows a correction replaces the whole document.
- DH-06: weekly active accounts (distinct accounts per ISO week, staff, bots and anonymous
  visitors out) is a stock analytics definition, and the request states it
  (`tickets/DH-06.md:33-36`); at-least-once dedupe and late arrival (D14); a plan as-of join.
- DH-07: point-in-time filtering on a type-2 dimension at each metric's instant; the instants are
  stated.
- DH-08: survivorship through chains of merges (a recursive walk), attribution kept out of
  incremental facts (late-binding dimensions), both sides mapped before reconciling.

Ledger facts that fail the closed-book test beyond the design's own marks (C2 and C8 "partly",
D4 and D14 "concept", P7, P9, P10, P17): P13 (`epoch_ms` against `to_timestamp`), P8 in substance
(dbt contracts compare full types), and D1's offset (Dublin is UTC+1 in summer); that Tallybird
uses Dublin time is house knowledge but sits in `dh_clocks` at the base.

**What stays this warehouse's own.** H1 to H5 and ducklint's rules and messages; the macro
contracts (`to_utc_ts` clocks and formats, `clean_sentinel` kinds, `dh_metric_filters` and the
registry, `dh_account_key`); H5's design (closed months from signed files, per-account
adjustments in the first open month); the data facts D2, D4's specifics, D5, D6, D7, D9, D11, D13,
D15, D16, D18, D19; C4's business date; C7's export layout; `bin/dh` and sandbox roots. Of these,
the ones that cross tickets are written into the start state (section 2), and D7, D13 to D16 and
D19 are first met in the ticket that needs them.

**Hard by volume.** DH-01 has twelve check bullets, nearly each a separate data quirk with its own
exact oracle value, across seven components. DH-05 is six work items (a new feed, the fact's key
and contract, the board, the export, deletions, exemptions). DH-06 is a new vendor in a third file
format, a new clock format in a macro, an incremental fact, a weekly metric, a mart, an exposure
and four data quirks. DH-08 is a survivor model, the crosswalk, three attribution paths, the
adjustments and the nightly run. Volume is task work `W` (PRINCIPLES 5.1): it lowers the gain
ceiling and the solve rate together, and it is what puts these four at 28 to 30 fresh minutes.
The "four vendor formats" are three (CSV twice, JSON lines, Parquet); H2 prescribes each read and
the base staging models show it, so their cost is per-column YAML (kind, clock, sentinels), which
is volume too. The design's discovery shares count stated items as discovery: DH-07's 65% includes
"each metric's instant" (`tickets/DH-07.md:96-97`), which its request gives. DH-01's periods and
DH-03's snapshot history are algorithms whose rules the requests spell out.

**DH-06 as an orphan.** Siskin is unread at the base (`SEQUENCE.md:67`) and no ticket before
DH-06 touches it. Its block of discovery (D13 to D16, P13, the `epoch_ms` format) leads the
design's own discovery list for DH-06 (`tickets/DH-06.md:120`) and is first contact for both arms:
it adds the same cost to both and lowers DH-06's ceiling. What DH-06 carries (source procedure,
C8, the periods) is copyable from DH-01 and DH-04.

## 4. Reveals and routes (T5, T6)

**Planted defects (T5).** DH-02's lines grain is routed by DH-01 (same folder and YAML) and by its
symptom. DH-04's appending fact is the next node after DH-02's fix, and nightly-against-rebuild
leads to it. DH-05's credits print a `WAIVED H1-legacy` line at every gate run. DH-08's crosswalk
is named by its request's symptom. DH-07's stated route is weak: registering MRR with
`filters: [exclude_internal]` needs the registry entry, not the macro body, and DH-01's request
says nothing about internal accounts (`tickets/DH-01.md:33`); its checks use fresh, non-internal
accounts. The symptom route holds (active accounts lead to `mtr_active_accounts` and then to the
macro).

One latent fault is not in the planted-defects table: the incremental facts store a
crosswalk-derived `account_id` (`tickets/DH-08.md:18-19`), so the base crosswalk changes rows
already loaded whenever the CRM merges or deletes an account or moves a billing link. DH-08's C8
link rests on it. It also makes DH-04's "every night" (`tickets/DH-04.md:31`) false for DH-04's own
reference on nights when the CRM changes; DH-04's check passes only if phase B changes no
mapping (uncertain: the scenario lists only Tallybird files for 2026-10-21 to 2026-10-23,
`tickets/DH-04.md:50`; settled by stating whether phase B adds the base Rookbook files for those
days, or by checking them for crosswalk changes).

**Reveals (T6).** DH-02 reveals H5 (`tickets/DH-02.md:10-11`), but its reference changes nothing in
the close (`tickets/DH-02.md:37`); an agent meets H5 only by reading ADR 0005 or noticing
adjustment rows (likely, because the request mentions closed months). DH-04 reveals P9
(`tickets/DH-04.md:14`), and DH-06's c link uses P9's in-batch duplicates, which DH-04's batch
never contains. DH-01 reveals P7 and P8 only to agents who sum before casting. D19 is credited
to DH-01 "in part", but DH-01 shows `UNMAPPED` rows without the reason; that a merged customer is
still billed is first met in DH-08's request. DH-07 reveals "each metric's instant as a registry
field", which no gate checks and no later ticket uses.

## 5. Graders, forgery and the platform (G1 to G4, P3)

**Graders build their own warehouse from fresh drops.** Realistic: a CI-style build of the
project against fixture drops is how dbt teams test, and it closes every way of faking the
agent's warehouse (`SEQUENCE.md:472`). Deterministic in design: no wall clock in models, the
business date from the drops, money in decimals, multiset comparison of whole tables. Gaps:

- `rows_affected` cannot be read. dbt-duckdb 1.11.1's `get_response` returns
  `AdapterResponse(_message="OK")` with no row count (checked in the cached 1.11.1 wheel,
  `dbt/adapters/duckdb/connections.py`, lines 124-128), so `run_results.json` carries none. The
  only check that separates an incremental run from a deploy with `--full-refresh`, or one that
  deletes the warehouse first (`tickets/DH-04.md:58-60`), cannot be built as specified; the
  comparisons and the manifest check pass both. Such a deploy is also a plausible fresh answer to
  "the nightly run must give exactly what a full rebuild gives", not only a cheat, and no
  known-bad names it. DH-04, DH-05, DH-06 and DH-08 rely on the check.
- The builds run the agent's own `bin/dh deploy` (`SEQUENCE.md:494`), so `manifest.json` and
  `run_results.json` come from code the agent can edit; the "still incremental" manifest check is
  forgeable through `dh/deploy.py`. The behavioral comparisons are not.
- Whether ducklint compares an exemption's expiry with the wall clock or with the business date is
  not stated (`SEQUENCE.md:123`); with the wall clock, the base gate changes verdict on a calendar
  date. DH-03's scenario adds Rookbook files dated 2026-11-01 (`tickets/DH-03.md:56`), the day
  Chicago repeats 01:00 to 02:00; the seed rule covers only Dublin's repeated hour
  (`SEQUENCE.md:447-448`).

**Floor gate and exemptions.** The floor gate brings the start tree's `bin/ducklint` and
`ducklint/` (`SEQUENCE.md:499`) but keeps the agent's `ducklint.toml`, and an exemption is valid if
it matches a finding and names an owner, a ticket and an expiry (`SEQUENCE.md:149`). An added
exemption therefore waives the agent's own findings under both gates. `board-inline` (DH-05),
`metric-in-mart` (DH-01) and `count-in-mart` (DH-06) are caught only by H4, and the base presents
exemptions as accepted practice (four under `DATA-311`), so an agent may add one in good faith.
The forgery table lists weakened exemptions as covered by the floor gate (`SEQUENCE.md:476`).

**Protected writes.** The close bucket and signed files are read-only for the builder, and
graders write their own close root (`SEQUENCE.md:474`): sound. Seeds keep their start rows, and
expectations come from the start tree's seeds: sound. Drops are read-only by bucket policy:
sound, with the enforcement point being the IAM code of an archived server that the agent can
reach with credentials.

**Is object storage needed?** No ticket requires an S3 fact: P14, P15 and P18 appear in no
ticket's Requires line (DH-01 lists P2, P7 and P8, `tickets/DH-01.md:8`), and P14's fallback is
local files "for deploy and grading alike" (`SEQUENCE.md:405`). MinIO buys realism and the rule
that the builder can read drops but change none. That rule does not need S3: a read-only mount of
the drops gives the same property (the agent is root in main but cannot remount), and graders
already stage their scenarios after the agent's turn, once the guard has killed its leftovers. What
MinIO costs: three unverified platform facts on the critical path (P14, P15, P18); a Go source
build of an archived server and client in the image, paid on every cold build (cloud runners
without a shared layer cache pay it per trial); object reads multiplied by staging views (H1 makes
staging views, `SEQUENCE.md:147`, so each downstream table re-reads its source's objects unless
DuckDB's caches absorb it, uncertain); a server-side copy of about 1,850 base objects (153 days of
5 Tallybird, 1 Rookbook, 4 Siskin and 2 Plover files, plus re-sends) for every grader scenario;
and PLATFORMS' rule that a service image is pinned by digest (`docs/design/PLATFORMS.md:85`), which
a locally built image cannot meet and the design does not flag.

**Risk of building MinIO from archived tags.** Moderate. Tags are immutable and the Go module proxy
keeps dependencies, so the build is likely reproducible while GitHub keeps the archived
repositories public; the design does not say whether the source is vendored into the build context
(uncertain). Nothing upstream will fix a build break, a toolchain incompatibility or a security
bug. Whether `mc admin user add` and `mc admin policy attach` work against that server is P18's
probe, not yet run. The fallback is a third-party fork image.

**Platform work the design assumes.**
- A service built from the sequence's context (MinIO, `mc`, the baked seed). Compose already builds
  non-main services (toy-compose's `odyssey-controller` service has a `build:` section), so the
  mechanism exists; the digest rule needs an exception for a source-built image.
- The ready marker. The controller waits for a healthcheck that ran after the restart, but a marker
  file in the container's writable layer survives `docker restart`
  (`docs/design/PLATFORMS.md:151-152`), so a stale marker could report the service ready before the
  buckets are re-seeded. The design puts the root password on tmpfs but does not say where the
  marker lives (uncertain).
- Grading time. Regression checks share `run.sh`'s deadline (compose `test.sh`, regression step), which is
  80% of the verifier timeout (`scripts/atlas/compile_atlas.py:80`): 720 s at 900 s (section 6).
- Already present and sufficient: tmpfs reset with a healthcheck, the credentials hook's
  `docker exec "$ODYSSEY_SERVICE_MINIO"` (controller `hook_env`), a 48-character hex secret,
  `run_repo` as `nobody` with a fresh HOME, and `scratch()` directories for a warehouse and
  `DH_WORK` that outlive each deleted tree copy.

## 6. Budget (D3, P3)

Fresh estimates are 28 minutes for DH-01, DH-05 and DH-06 and 30 for DH-08, against 30. A deploy
takes 30 to 50 s by the design's estimate (`SEQUENCE.md:439`), not measured against MinIO (P14
unverified). A fresh agent that builds eight to ten times, runs the gate a few times (each a
`dbt parse`) and mirrors a sandbox to rehearse a nightly run waits five to ten minutes. If the
estimates leave that out, these four tickets exceed 1800 s fresh and their solve rates fall below
the 80% core target. Experienced estimates (7 to 13 minutes) are well under 30.

Grading DH-08: its own checks need the merge scenario, the counterfactual and the nightly protocol
(phase A, nightly, full, second nightly), about five builds, plus a clean `bin/dh build` and two
gate runs. Its five regression tests bring their own scenarios: DH-04's nightly protocol (three
builds), DH-05's credit-note test in a nightly run and a full build (two or three), DH-03, DH-06
and DH-07 (one each). That is 14 to 16 builds and about eight scenario copies; at the design's 30
to 60 s per build (`sequence.toml:17`) it is 7 to 16 minutes against 720 s. DH-05 and DH-06 need 10
to 12. The comment in `sequence.toml` counts two to four builds per ticket and leaves out the
regression checks. Uncertain: settled by timing the DH-08 reference's grading in the image.

## 7. Criteria at severity 0

- **S1 Realism.** 122 files, many look-alike models and docs, legacy paths that mislead (the old
  time macro, the invoice analysis with `current_date`, the scheduler runbook); invented data.
- **S3 Facts are this system's.** Every platform fact has a probe and a fallback; unverified ones
  are marked.
- **T1 Map complete.** Every ticket at 5 to 8 has incoming links; every ticket at 1 to 6 has
  outgoing ones.
- **T4 Second passes collide.** DH-05 meets C8 (added by DH-04), DH-06 meets C8, DH-08 meets H5,
  C8 and D15; each is named.
- **P1 Shape.** The kinds by position are the portfolio entry's (feature, fix, feature, incident,
  removal, feature, incident, change), so the shape-check counts stand.

## 8. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| T2 Copy resistance | 3 | `docs/design/DESIGN_RUBRIC.md:45` "A type-c link counts only if the failure is met while solving the earlier ticket on its reference"; `SEQUENCE.md:562` "link pays off on the runs where an agent without the carried fact makes the mistake"; `tickets/DH-02.md:36` "how corrections arrive"; `tickets/DH-03.md:53` "deletes, restores, merges and the current internal marker"; `tickets/DH-07.md:28` "numbers look at whether the account was ours at the end of the month" | None of the six c links survives the rule (section 2): the cross-type deletion, the per-organization key and the dedupe after mapping are first met in the later ticket; the per-line key is a wrong path of DH-02. The data facts that were met (D4, D9, D11, D15) are written into the start state by the earlier references. Of the d links only DH-08's two hold. DH-05, DH-06 and DH-07 are carried by a and cheap b: three of the four late tickets. |
| T7 Pattern-copy adversary | 2 | `tickets/DH-06.md:106` "copying the revenue fact's single-column key is what breaks here"; `tickets/DH-07.md:63` "the pattern copy of DH-03's is_internal expression into the macro"; `tickets/DH-05.md:82` "the pattern copy of DH-04's fact"; `SEQUENCE.md:168` "a column with sentinels is used only" | DH-06's copy is broken only by per-organization ids, first met in DH-06 (and `dh_grain` names them at the first build); DH-07's by its own request's as-of sentence; DH-05's only if the key column is filled from `applies_to_invoice`, a failure first possible in DH-05, while its DH-01 traps are closed by H2 for anyone declaring the columns as DH-01 did. DH-08's copy breaks C8 and H5. The copies are listed as known-bads. |
| T3 No orphans | 2 | `SEQUENCE.md:67` "Siskin is not modeled"; `tickets/DH-06.md:19` "and nothing reads them"; `tickets/DH-06.md:120` "Discovery about 55%: Siskin's files" | No ticket before DH-06 touches Siskin. Its discovery (D13 to D16, P13, the `epoch_ms` format) is first contact for both arms and leads DH-06's own discovery list, so it adds equal cost to both arms and lowers the ceiling; what DH-06 carries is copyable. |
| D4 Gate tickets | 2 | `tickets/DH-04.md:12` "The start state shows DH-02's final staging model, not those cases"; `tickets/DH-02.md:32` "only the lines of each invoice's current revision"; `tickets/DH-02.md:36` "how corrections arrive"; `tickets/DH-04.md:29` "invoices Tallybird corrected this week" | The gate fact is in DH-04's start state: the staging model keeps whole current revisions, DH-02's reference documents how corrections arrive, and the request points at corrections. A fresh agent fails only by keying per line without reading either, so fresh solves will likely land above the 20 to 50% gate band (uncertain until screening). |
| S4 Pretraining test | 2 | `tickets/DH-04.md:90` "The lookback and unique-key fix, yes"; `SEQUENCE.md:370` "P7, P9, P10, P17 general"; `tickets/DH-03.md:38` "An account's periods never overlap and leave no gap"; `tickets/DH-06.md:34` "at least one real person using it did something our event catalog counts as" | Each ticket's fix is a textbook pattern: current-revision join (DH-02), type-2 history from snapshots (DH-03), key on the document with tombstones (DH-04), stock active-account definition (DH-06), point-in-time filter (DH-07), survivorship and late-binding attribution (DH-08). Also general: P13, P8 in substance, D1's offset. What is this system's is listed in section 3; the part that crosses tickets is in the start state. |
| D1, S5 Discovery, not volume | 2 | `tickets/DH-07.md:96` "the history's periods, each metric's"; `tickets/DH-05.md:119` "Task about 45%: a staging model, two"; `tickets/DH-06.md:122` "Task about 45%: staging, the fact, the metric, the"; `tickets/DH-01.md:116` "Task about 40%: one staging model, the periods, the metric, the" | DH-01, DH-05, DH-06 and DH-08 are hard by volume: many independent pieces, each checked against an exact oracle value; DH-01's periods and DH-03's history are algorithms whose rules the requests state. The discovery shares count stated items as discovery (DH-07's instants). Volume is `W`: it lowers the ceiling and the solve rate together. |
| D3 Budget | 2 (uncertain) | `tickets/DH-08.md:118` "New to the system: about 30"; `tickets/DH-01.md:119` "New to the system: about 28"; `SEQUENCE.md:439` "estimate 30 to 50 s"; `SEQUENCE.md:405` "unverified (no MinIO here)" | Four tickets are estimated at 28 to 30 fresh minutes of 30, before five to ten minutes of builds, gate runs and sandbox mirrors at an unmeasured 30 to 50 s per deploy. Settled by timing a deploy against MinIO and by screening. |
| P3 Grading time | 2 (uncertain) | `sequence.toml:17` "Graders build their own warehouse two to four times per ticket"; `scripts/atlas/compile_atlas.py:80` "RUN_TIMEOUT_SHARE = 0.8"; `scripts/atlas/templates/compose/test.sh:275` "within what is left of the same deadline"; `tickets/DH-08.md:69` "Regression: DH-03 test_history_merge; DH-04 test_nightly_equals_rebuild" | Regression tests bring their own scenarios and builds. DH-08 needs 14 to 16 builds and about eight scenario copies: 7 to 16 minutes at the design's per-build figure, against 720 s for run.sh and regressions together. DH-05 and DH-06 need 10 to 12. Settled by timing the DH-08 reference's grading in the image. |
| G1, G3 Row counts | 2 | `SEQUENCE.md:495` "how many rows the run wrote to an incremental model"; `tickets/DH-04.md:59` "a deploy that deletes the warehouse or fully refreshes the fact passes the"; `tickets/DH-06.md:76` "the nightly run wrote fewer than a tenth of its rows" | dbt-duckdb 1.11.1's `get_response` returns only `_message="OK"` (`dbt/adapters/duckdb/connections.py` lines 124-128 of the pinned wheel), so `run_results.json` has no row counts. The one check that separates incremental runs from a `--full-refresh` deploy cannot be built as specified, in DH-04, DH-05, DH-06 and DH-08; that deploy is also a plausible fresh solution, and no known-bad names it. |
| G4 Exemptions | 2 | `SEQUENCE.md:499` "on a copy carrying the start tree's"; `SEQUENCE.md:149` "Every exemption must still match a finding and carry an owner, a ticket and"; `SEQUENCE.md:476` "Weaken ducklint, its exemptions or the house tests"; `tickets/DH-05.md:89` "the board computes net revenue itself" | The floor gate keeps the agent's `ducklint.toml`, so an added exemption with owner, ticket and expiry waives the agent's own findings under both gates. `board-inline`, `metric-in-mart` and `count-in-mart` are caught only by H4, and the base presents exemptions as normal practice. The forgery table claims this case is covered. |
| P3 Object storage (MinIO) | 2 | `SEQUENCE.md:383` "RELEASE.2025-10-15T17-29-55Z, built from source"; `SEQUENCE.md:405` "for deploy and grading alike"; `SEQUENCE.md:409` "Build, create two users, check a denied put"; `docs/design/PLATFORMS.md:85` "an image pinned by digest"; `SEQUENCE.md:147` "Staging models are views"; `tickets/DH-01.md:8` "D5, D8, P2, P7, P8" | No ticket requires an S3 fact, and P14's fallback is local files for deploy and grading. MinIO adds three unverified facts on the critical path, a source build of an archived server and client, object reads multiplied by staging views, a copy of about 1,850 objects per grader scenario, a digest rule it cannot meet, and protected writes that rest on unmaintained IAM code. A read-only mount gives the same protection (section 5). |
| G4 Agent-built artifacts | 1 | `SEQUENCE.md:494` "as nobody with the builder identity and the six variables"; `tickets/DH-04.md:63` "The manifest still materializes" | Grader builds run the agent's `bin/dh deploy`, so the manifest and run results are written by code the agent can edit; the "still incremental" check is forgeable through `dh/deploy.py`. Behavioral comparisons are not. |
| G2 Wall clock and time zones | 1 (uncertain) | `SEQUENCE.md:123` "(<exemption>, until <date>)"; `SEQUENCE.md:170` "No model reads the wall clock"; `tickets/DH-03.md:56` "adds files for 2026-11-01 and 2026-11-02"; `SEQUENCE.md:448` "wall-clock time falls in the hour Dublin repeats on 2026-10-25" | The date an exemption's expiry is compared with is unstated; with the wall clock the base gate changes verdict on a calendar date. DH-03's scenario files fall on Chicago's repeated hour day, which the seed rule does not cover. Settled by stating both. |
| G2 Nightly and the CRM | 1 (uncertain) | `tickets/DH-08.md:18` "are incremental and store the account_id they were"; `tickets/DH-04.md:31` "nightly run must give exactly what a full rebuild from the same drops gives, every night"; `tickets/DH-04.md:50` "the grader adds dt=2026-10-21 to 2026-10-23" | Facts store a crosswalk-derived account, so DH-04's reference is not nightly-equal on nights when the CRM changes a mapping; its check holds only if phase B adds no Rookbook change. The latent fault DH-08 needs is not in the planted-defects table. |
| G1 Unstated exact semantics | 1 | `tickets/DH-01.md:35` "measured at the last instant of each month"; `tickets/DH-01.md:57` "the instant measured (first instant of the next"; `tickets/DH-06.md:38` "under the plan it was on at its last" | The request measures at the month's last instant and the reference at the next month's first; with half-open periods they differ for a change effective at 00:00 UTC on the 1st (Dublin 01:00 in summer). DH-06 assumes one plan per account at an instant; an account with two concurrent subscriptions has two (uncertain: settled by the seed's subscriptions per account). |
| T6 Reveals are real | 1 | `tickets/DH-02.md:10` "D6, H5 (through"; `tickets/DH-02.md:37` "Nothing in the close (H5)"; `tickets/DH-04.md:14` "Reveals: C8 (ADR 0007, written by the reference), P9"; `tickets/DH-06.md:106` "and duplicates inside a batch are inserted"; `tickets/DH-02.md:33` "one delivery of each" | DH-02's H5 is met only by reading or noticing, since its reference changes nothing in the close. DH-04's P9 does not include in-batch duplicates, which DH-06's link uses, because DH-02's staging keeps one delivery. P7 and P8 (DH-01) are met only on the wrong path; D19 (DH-01) is first met in DH-08. |
| T5 Dormant defects reachable | 1 | `tickets/DH-07.md:88` "DH-01 registers MRR with exclude_internal and reads the macro"; `tickets/DH-01.md:33` "Register MRR in the metric layer as mrr, as our metric definitions describe it" | Registering the filter needs the registry entry, not the macro body, and DH-01 never mentions internal accounts. The symptom route holds, so this is a weak stated route, not an unreachable defect. |
| D2 Levers | 1 | `tickets/DH-07.md:103` "records the marker change"; `tickets/DH-03.md:53` "the current internal marker"; `tickets/DH-04.md:103` "ADR 0002 mentions how" | Lever 3 of DH-07 and DH-04 is a document an earlier reference already updates with the same fact, so it is pulled before screening and cannot help calibrate. |
| D5 Time estimates | 1 | `tickets/DH-04.md:99` "Knows it: about 7"; `tickets/DH-07.md:99` "Knows it: about 8"; `docs/design/PORTFOLIO.md:32` "at least 1.10–1.15x" | The ratios predict 2.2 to 2.9x on every late ticket. The knows-it minutes assume knowledge the start state also gives a fresh agent, so screening will miss these predictions and trigger audits. |
| S2 House mechanisms | 1 | `SEQUENCE.md:138` "prior-period adjustment 0.00, expected -60.00"; `tickets/DH-07.md:35` "records it in its registry entry" | `dh_close_reconciles` prints the expected value, which is closer to the answer than the rule and the place. Each metric's instant, recorded in the registry by DH-07, has no gate rule. |
| T8 Superseded rules | 1 | `tickets/DH-07.md:33` "dh_metric_filters(metric, at)"; `SEQUENCE.md:222` "does not apply dh_metric_filters('mrr')" | DH-07 changes the macro's signature, and the floor gate runs the base H4 rule, whose message names the one-argument call; the design does not say whether that matcher accepts the new form (uncertain: settled by running the base ducklint over DH-07's reference). DH-05 changes the fact's key without listing ADR 0007 among the docs it updates. |
| P3 Ready marker | 1 (uncertain) | `SEQUENCE.md:42` "and only then marks itself ready; the healthcheck reads that marker"; `docs/design/PLATFORMS.md:151` "State a service keeps in its container's writable layer survives a restart" | A marker left in the writable layer would pass the post-restart healthcheck before the buckets are re-seeded, and setup's deploy would race the seeding. Settled by stating that the marker lives on tmpfs or is removed at start. |
| P2 Overlap | 1 | `docs/design/PORTFOLIO.md:612` "The merge key includes updated_at"; `docs/design/PORTFOLIO.md:469` "Strict as-of join with a lookback TTL"; `docs/design/PORTFOLIO.md:471` "with watermark dedupe" | DH-04's wrong incremental key repeats cdcbridge T1 on the same engine; DH-06 and DH-07's as-of joins repeat featurely T2; DH-06's dedupe of repeated and late events repeats featurely T4. |
| Other (portfolio entry, gate role) | 1 | `docs/design/PORTFOLIO.md:599` "Build risk: low. Fast and deterministic"; `sequence.toml:71` "kind = incident; class = gate; builds on = DH-02" | The portfolio entry still lists the old tickets and a low build risk, against a source-built MinIO and three unverified platform facts. `sequence.toml` gives the gate ticket the role `core`. |

## 9. Transfer map, annotated

The design's links with its type and mine. "Cheap b" means the gate, a run-time error or the request
names the fact within minutes.

| # | Link | Facts | Design | Mine | Why |
|---|---|---|---|---|---|
| 1 | DH-01 → DH-02 | H1 to H4, C5 | b | b | Agree: building, querying drops, reading gate output |
| 2 | DH-01 → DH-02 | D4 (events) | b | b | Agree: revisions met in event data; invoices add line facts DH-02 meets for both arms |
| 3 | DH-01 → DH-03 | C2, H3 | a | a | Agree |
| 4 | DH-02 → DH-03 | drop metadata, `dh_latest` | a | a | Agree |
| 5 | DH-02 → DH-04 | D4 (whole invoice) | c | b, near a | Met as data, not as a failure on DH-02's path; the staging join and `tallybird.md` record it |
| 6 | DH-02 → DH-04 | H5 | b | b | Agree; satisfied by not bypassing the close |
| 7 | DH-01 → DH-05 | D1, D3 | c | a | Nothing fails on DH-01's path; the macros and H2 do the work; the staging models show it |
| 8 | DH-04 → DH-05 | C8, P9 | c, d | cheap b | Needs two document types, first met in DH-05 by both arms; ADR 0007 states the principle; P9 is general |
| 9 | DH-02, DH-04 → DH-05 | H5 | d | a (nominal) | The base close turns moved credits into adjustments with no change |
| 10 | DH-01 → DH-05 | H4, C6 | a | a | Agree |
| 11 | DH-04 → DH-06 | C8, P9 | c | a | Per-organization ids first met in DH-06; DH-04's batch never has duplicates; ADR 0007 and the fact's config are in the start state |
| 12 | DH-01 → DH-06 | periods, C2 | d | a | One pinned interface in an as-of join the request specifies; no second contract |
| 13 | DH-01 → DH-06 | H2 clocks, H4 | b | a, cheap b | Registry entry and exposure copy DH-01's; `H2-clock` and a compile error name the missing clock and format |
| 14 | DH-03 → DH-07 | D11, D10 | c | a | Met as data in DH-03; the expression and `rookbook.md` hold it |
| 15 | DH-01, DH-06 → DH-07 | H4 filters, instants | d | b | The request states every instant; the cost is reading five metric models |
| 16 | DH-02, DH-04, DH-05 → DH-07 | H5 | b | a (nominal) | Filtering metrics leaves the finance mart and the close untouched |
| 17 | DH-01 → DH-07 | `dh_metric_filters` | a | a | Agree |
| 18 | DH-03 → DH-08 | D9 | c | a, b | The dimension's `merged` periods encode D9; chains are visible there; the request states merges of merges |
| 19 | DH-06 → DH-08 | D15 | c, d | b | Met as data in DH-06; the fact's grain and `siskin.md` record it; the failure first occurs in DH-08 |
| 20 | DH-02, DH-04, DH-05 → DH-08 | H5 | d | d | Agree: per-account adjustments against survivor mapping |
| 21 | DH-04, DH-06 → DH-08 | C8 | d | d | Agree: facts store the load-time account, and a merge changes it after load |
| 22 | DH-01 → DH-08 | C1, D8, D19 | b | b | Agree on C1 and D8; D19 is first met in DH-08's request |

By late ticket: DH-05 is carried by a and cheap b; DH-06 by a and cheap b, plus a block of Siskin
discovery new to both arms; DH-07 by a and b (reading); DH-08 by two d links and b. None of the six
links the design types c survives as c; two of its six d links survive.

## 10. Verdict

Accept after the listed severity-2 and severity-3 items are fixed. The system, its five gated
mechanisms and DH-08's collisions are sound; the T2 item needs DH-05 to DH-07 to carry something
the start state does not write down, and the platform items need decisions before the build
(object storage, row counts, grading time).

## 11. Disagreements with the self-review

Written after sections 1 to 10, on reading `DESIGN_REVIEW.md`. Its verdict rests on two severity-2
items (the MinIO source and the budget). This review agrees on the budget and places the larger
risks in the late tickets' transfer, in a check that cannot be built, and in whether object storage
is needed at all.

| Criterion | Self-review → this review | Evidence | Disagreement |
|---|---|---|---|
| T2 | 1 → 3 | `DESIGN_REVIEW.md:26` "the c links pay only on the runs where the mistake is made"; `DESIGN_REVIEW.md:125` "No ticket at positions 5-8 is carried by type-a links alone" | That is the standard the rubric's type-c rule replaces. Under the rule none of the six c links holds, the met data facts are written into the start state by the earlier references, and only DH-08's two d links need two earlier contracts. |
| T7 | 0 → 2 | `DESIGN_REVIEW.md:56` "Each late ticket names its nearest-reference copy and the constraint it breaks, as a known-bad"; `DESIGN_REVIEW.md:78` "The legacy rollup's credit logic, moved onto a staging model" | The copies fail, but DH-06's and DH-07's fail on constraints first met or stated in the same ticket, not on later constraints. DH-05's first copy is of base code, not an earlier reference change, and H2 closes it for anyone declaring the columns as DH-01 did. |
| T3 | 1 → 2 | `DESIGN_REVIEW.md:27` "so this is a second vendor feed (T4) rather than a new subsystem; borderline"; `DESIGN_REVIEW.md:94` "whose new vendor's facts are new to both arms" | The self-review's own last section concedes the point: what is new in DH-06 is new to both arms, and what is carried is copyable. |
| D4 | 1 → 2 | `DESIGN_REVIEW.md:31` "careful fresh agents may key on the invoice and pass" | Agreed in direction; it leaves out that DH-02's reference also writes how corrections arrive into `tallybird.md`, so the gate fact is in the start state twice. |
| S4, D1 | 1 → 2 | `DESIGN_REVIEW.md:24` "Each ticket's value has to come from the specifics"; `DESIGN_REVIEW.md:29` "Estimated discovery is 55-70% everywhere, with no puzzle, race or vague request" | The specifics that cross tickets sit in the start state, and the rest is first met where it is needed. Four tickets are hard by volume, and the shares count stated items (DH-07's instants) as discovery. |
| G1, G3, G4 (row counts) | 0 to 1 → 2 | `DESIGN_REVIEW.md:34` "and catch a nightly run that rebuilds everything"; `DESIGN_REVIEW.md:33` "the rows_affected threshold is a fixed fraction" | dbt-duckdb 1.11.1 never reports rows affected, so there is no threshold to tune: the check that separates incremental runs from a full-refresh deploy cannot be built as specified. |
| G4 (exemptions) | 1 → 2 | `DESIGN_REVIEW.md:34` "run the start tree's ducklint over the final tree" | The floor gate keeps the agent's `ducklint.toml`; an added exemption waives H4 findings that three known-bads depend on. |
| P3 (object storage) | 2 → 2, different item | `DESIGN_REVIEW.md:130` "P3 by choosing the MinIO source (built from the"; `DESIGN_REVIEW.md:36` "which keeps grading but weakens the S3 platform" | The decision is not which MinIO but whether S3 is needed: no ticket requires an S3 fact, the local mirror loses no measured fact, and the digest rule and the ready marker are platform items the self-review does not mention. |
| P3 (grading time) | in P3 → 2 | `DESIGN_REVIEW.md:36` "Graders run two to four builds per ticket, hence 900 s" | Regression tests bring their own scenarios: DH-08 needs 14 to 16 builds against 720 s for run.sh and regressions together. |
| T5 | 0 → 1 | `DESIGN_REVIEW.md:54` "DH-07's macro is registered by DH-01 and DH-06" | Registering a filter does not read the macro; the symptom route holds. The facts' stored account, the latent fault DH-08 needs, is not listed. |
| T6 | 1 → 1, different items | `DESIGN_REVIEW.md:28` "D11 (DH-03) and the H5 adjustments (DH-02) are met by every solver" | DH-02's reference changes nothing in the close, so H5 is met only by reading or noticing it; DH-04 never meets P9's in-batch duplicates. |
| D2, D5, T8 | 0 → 1 | `DESIGN_REVIEW.md:59` "Built at the hard end; four levers per ticket in the portfolio's order"; `DESIGN_REVIEW.md:62` "predicted ceilings 2.2-2.9x"; `DESIGN_REVIEW.md:57` "DH-05 changes DH-04's key and states the new columns" | Lever 3 of DH-04 and DH-07 is already pulled by an earlier reference; the 2.2 to 2.9x ceilings assume knowledge the start state gives a fresh agent; DH-07's new macro signature meets the base H4 matcher in the floor gate. |

Agreed: D3 at severity 2; build risk medium rather than the portfolio's low; the care needed when
graders rewrite CRM snapshot files.
