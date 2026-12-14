# featurely growth log

The plan is `GROWTH-PLAN.md`. Newest entry last.

## S0 wall and first growth (2026-12-06, v2 builder)

- size: 301,580 (v1) -> 169,032 (after the wall: seed, featctl and gate out of the repository) -> 237,280 chars
- added: `docs/contracts/*.yaml`, `featurely/contracts/` (spec, check, report, cli), `featctl contracts`,
  job `contracts-nightly`, ADR 0014, `docs/runbooks/landing-contracts.md`, `tests/test_contracts.py`;
  `featurely/training/rules.py` (named builder rules with pins), `featurely/datasets/` (store, ops,
  cli), `featctl dataset`, ADR 0010, training-sets runbook section, `tests/test_datasets.py`;
  `docs/postmortems/` (2025-10-14, 2025-12-03).
- base contracts changed: `build-train-set` builds through `rules.training_sql` (`latest_run` runs
  `pit.training_sql` unpinned, its own pinned SQL when a saved set pins runs); `meta.datasets`;
  production saves four datasets and label drops w03-w09; `deploy` restores `train/`.
- tickets: FT-02 reference now reads `meta.runs.served_from` and adds rule `served_at`; checks
  `test_pit_follows_served_history`, `test_saved_datasets_reproduce`; known-bads `registry-lag-join`,
  `dataset-rule-replaced`. FT-05's builder hunks and FT-02/FT-05/FT-06 known-bads ported.
- checks run: unit tests 46 pass; gate 0 findings at every start state; dev stack: FT-02 reference 1,
  its two new known-bads 0; reference chain: all 1 after restoring FT-05's streaming refusal change.
  Harbor revalidation of all eight, the chain and the base probe: see `HARDENING-V2.md` "v2 build".
- Harbor revalidation, first attempt: FT-01 PASS; FT-02 FAIL on one known-bad (`ttl-in-where` passed
  `test_pit_format`): `build-train-set` was pinning `latest_run` on every build, so edits to
  `pit.training_sql` (the v1 known-bads, or an agent's in-place fix) had no effect. Fixed: only
  `dataset save` pins (`build(pin=True)`); a plain build runs the current rule unpinned. FT-05 builder
  hunks regenerated. Revalidation (box 1, `~/fl-v2-validate2`): all eight `validate_ticket` PASS,
  `validate_chain --offline --paired` PASS, base probe PASS (its plugin hunk rebased).
- open: the dataset content hash leaves out `label_time` (FT-02's reference fixes offset parsing).
  The production generator's accounts stream (PF8) is S1's.

## S1 Entities, accounts and erasure (2026-12-06)

- size: 238,116 -> 362,305 chars (+124,189; the plan's 237,280 was measured before a test cache
  file was excluded). Short of the stream's "about 150k": what was added is all real code, tests and
  docs; nothing was written to fill the number.
- added:
  - `featurely/entities/`: `ids.py` (registry id kinds, the minted owner of `<owner>:<n>`),
    `directory.py` (`Directory`: changes applied in event order as known at a moment, `owner_of`,
    `owner_at`, `history`, `accounts(profiles)`, `moved()`, anomalies; `load(cfg, at)`, cached
    `owner_of()`), `store.py` (reads `stg.accounts` read-only), `fold.py` (`entities.fold`: account
    rows with a rule per ref, sum/owner/min/max/any, no default);
  - `featurely/entities/erasure/`: one id or a batch, in order landing (batch files rewritten, a
    tombstone per batch and request in `<source>/erasures.jsonl`), offline (`raw.events`,
    `raw.account_owners`, every `snap.*` run, `meta.runs.rows`), online (keys the encoder builds,
    plus a SCAN of `keys.view_patterns` narrowed by the glob-escaped id; a key counts only when
    `decode_key` gives the id and the encoder rebuilds that exact key; built keys the two disagree on
    are "ambiguous", left alone and reported as still held), artifacts (exports, scores, reports,
    labels, train; CSV, JSON lines, Parquet), log (`erasures/log.jsonl`, a salted digest, never the
    id); refuses a store of another `KEY_FORMAT`;
  - `tools/erase_customer.py` (`--request`, `--dry-run`, `--verify`, `--batch FILE.jsonl`, `--log`,
    `--store`, `--json`);
  - `docs/contracts/accounts.yaml`, `docs/adr/0012-entities-and-erasure.md`, `docs/runbooks/erasure.md`;
  - `tests/test_entities.py` (24: ids, directory semantics, known-at, ingest and staging of the
    source, a randomized check against "latest known change wins", fold),
    `tests/test_entities_erasure.py` (18: every store, glob escaping against a Redis-glob double,
    owner vs member, round trip, ambiguous keys, idempotence, key-format refusal, batch = one by one,
    the script).
- base contracts changed:
  - `featurely/landing.py`: `ACCOUNTS`, `ALL_SOURCES = SOURCES + (ACCOUNTS,)`. **`SOURCES` is
    unchanged** (the sources features read): FT-03's gold and six of its known-bads have the
    `SOURCES` line and ingest's INSERT column list in their hunk context, and FT-03 is not this
    stream's to rewrite. Ingest, `landing ls|show`, the contracts report and erasure iterate
    `ALL_SOURCES`.
  - `featurely/offline/ingest.py`: `COLUMNS` gains `owner_id`; the shared INSERT into `raw.events`
    is unchanged; accounts batches also write `raw.account_owners (batch_id, event_id, owner_id)`.
  - `featurely/offline/staging.sql`: table `raw.account_owners`, view `stg.accounts` (test accounts
    dropped). No `known_accounts`: no feature reads accounts.
  - `featurely/contracts/report.py`: `ALL_SOURCES` (the "adding the source" exception).
  - `legacy/csv_export/export.py`: the fold is `entities.load(cfg).accounts(profiles)` (accounts as
    known at the export's moment); with no accounts changes it is the old id-prefix fold.
  - `tests/test_contracts.py`: five contracts (one line).
  - Production (`environment/production/`): PF8, a fifth source `accounts` from its own random stream
    after every other event (the other four sources' files are byte for byte what they were):
    member_added for plans created after the service started landing changes, 12 member_moved in
    February (members active since 1 February, to other active owners), 5 member_removed in January
    (the profile becomes an account of its own). Named customers' plans left out. `facts.json` gains
    `accounts` (moved, removed, added count); the build logs a PF8 line.
  - `testing/fl_lib.py` (synced to every ticket): `SOURCES` gains `accounts`; graders' own
    `accounts_directory(landing, moment)`, `minted_owner`, `owner_of`.
- golds and known-bads: every gold, known-bad and known-good of FT-01..FT-03 and FT-05..FT-08
  applies with `git apply` unchanged on the new start states. `rebase.sh` (run on a scratch copy of
  the sequence): no NEEDS HANDS; its regenerated FT-03 gold and known-bads differ from the files only
  in `index` and `@@` lines, so those files were left as they are. FT-04's gold and its 11 known-bads
  were ported (the post-state of each, then the scorer's and the plan report's fold moved from
  `split(":", 1)[0]` to `entities.load(cfg)` / `directory.owner_of`, inputs.yaml's comment).
- tickets:
  - FT-04: check `test_scores_identical_on_production` (fail-to-pass; production copy released by the
    start tree, the grading copy's `online` deploy, the start tree's export and scorer on a copy of
    the home as reference; the graders assert production has members on another plan than their id
    names, with `fl.accounts_directory`); known-bad `fold-by-id-prefix` (the old reference), must_fail
    that check. Redis db 28.
  - FT-08: check `test_erasure_after_migration` (fail-to-pass; a member erased with the start tree's
    script before the trusted deploy, an owner erased with the grading copy's after it; both have
    nothing at any served version's locked slot, in the landing area or `raw.events`, `--verify`
    exits 0, and every other customer's served values, the owner's members included, are unchanged).
    At FT-08's start the FT-07 layout gives an owner's version-2 counters and its member's version-1
    counters one key, so the owner's erasure takes the member's counters, and the early member's own
    keys are ambiguous and stay. FT-08's gold needed no change: erasure builds and reads keys only
    through `keys.py`. Redis db 29.
- checks run:
  - unit tests 88 pass (46 before); gate 0 findings, unit tests green and confession search clean at
    every start state (the only hits are FT-07's and FT-08's references stating their own facts, as
    before);
  - dev stack (odyssey-build-1): reference chain FT-01..FT-08 all reward 1 (round 1, before the batch-erasure and fold additions); round 2 on the final base: FT-04 nop reward 0 with all five fail-to-pass checks failing cleanly; all 12 FT-04 known-bads reward 0 with their must_fail failing (`fold-by-id-prefix` fails only `test_scores_identical_on_production`; every ported known-bad that folds or scores also fails it); FT-08 nop reward 0 with all six fail-to-pass checks failing, `test_erasure_after_migration` included; reference chain FT-01..FT-08 all reward 1 (FT-04 grade 32 s, FT-08 113 s). Stack brought down.
- decision 3: the plan assigns FT-06's d-link to S2. What it needs from S1 is in place: PF8 in
  production, `entities.load`/`owner_of`/`fold`, and the graders' `fl.accounts_directory`/`owner_of`.
- open:
  - S2: fold with `entities.load(cfg).accounts(...)` and `entities.fold` (care card, FT-06's
    reference keeping the plan report and care card folding); never by the id. FT-06's
    `removal-pass-ignores-erasure` known-bad (HARDENING 4.6) is not built.
  - Docs not in this stream's paths and now behind: `docs/landing.md` (sources list, the accounts
    events), `docs/architecture.md` (components table: entities, erasure; FT-04's gold edits that
    table, mind its context), `registry/entities.yaml` (members move), `docs/consumers.md`.
    `tools/land_batch.py` still offers `landing.SOURCES` (no accounts by hand).
  - Integration pass: FT-04 and FT-08 `hints.md`, `trace_metrics.yaml`, a reachability probe for PF8
    (`featctl query` of `stg.accounts` where `type = 'member_moved'`; a diff of production's scores
    against an id-prefix fold), Harbor `validate_ticket` for FT-04 and FT-08 (not run here),
    `rebase.sh` will refresh FT-03's patch headers.

## S2 Scoring framework, models and the care card (2026-12-06)

- size: 362,305 -> 501,044 chars (+138,739). Short of the stream's "about 170k": everything added is
  real code, tests and docs; nothing was written to fill the number.
- added:
  - `featurely/scoring/`: `transforms.py` (named, parsed, hashed transforms: none, dollars, cap:N and
    the older `cap_180`, floor, clip, flag, log1p, bucket, zscore, per_day), `spec.py` (input specs
    `models/specs/<name>.yaml`: source `sdk` with a population of views, excluded id kinds and
    `accounts: true` folding profiles by `entities.fold` with a rule per input and no default; source
    `csv` for a file a job wrote; checks against the registry and the consumer's declared reads; spec
    hash), `sources.py` (Frame; SDK reads filled values only, accounts by `entities.load(cfg)`),
    `models.py` (logistic, scorecard, rule_pack; explain), `jobs.py` (`models/jobs.yaml`; whole-file
    writes plus a manifest naming no customer; explain), `compare.py` (diff of two nights by row id),
    `cli.py` (plugin `featctl score list|show|run|explain|diff|check|transforms`);
  - `models/`: `basket_propensity_v1.json` (scorecard), `rules/refund_watch.yaml` (Risk),
    `rules/care_flags.yaml` (customer care), `specs/{nightly_export,basket_propensity,refund_watch}.yaml`,
    `jobs.yaml` (basket-propensity, refund-watch); churn v3/v4 files unchanged;
  - `consumers/care_card/` (`main.py`, `card.py`, `card.yaml`): one card per account under the
    owner's id, talking points from `care_flags`, `profiles_on_plan` by the directory; names no
    member; reads the export's rows through `models/specs/nightly_export.yaml` (the only place that
    names `customer_features_`);
  - `docs/adr/0011-scoring.md`, `docs/runbooks/scoring.md`, `docs/runbooks/care-card.md`;
  - tests: `test_scoring_{transforms,spec,models,sources,jobs}.py`, `test_care_card.py`,
    `scoring_fakes.py` (FakeClient over the real registry). 88 -> 190 unit tests.
- base contracts changed (additive, appended at the files' ends): `registry/consumers.yaml` gains
  `care_card` (reads []), `basket_propensity`, `risk_watchlist`; `deploy/commands.yaml` gains plugin
  `score`; `deploy/schedule.yaml` gains basket-score 01:10Z, refund-watch 01:15Z, care-card 01:20Z
  (after csv-export). No golds or known-bads of FT-01..FT-08 needed a change for the base: `rebase.sh`
  on a scratch copy, no NEEDS HANDS, content-identical patches (only `index`/`@@` lines move, left as
  they are).
- tickets:
  - FT-04: reference rewritten: the churn scorer runs scoring job `churn` (churn_v4 over the new
    shared spec `models/specs/account_features.yaml`: views customer_core and customer_refunds,
    accounts, sessions and refunds `sum`, the rest `owner`, transforms as the export); the care card
    moves onto the same spec (`card.yaml`, its declared reads, schedule after online-daily);
    `nightly_export.yaml` and `consumers/churn_scorer/model.py` deleted (no `inputs.yaml` any more);
    care card tests ported to SDK values; ADR 0008/0011, consumers.md and the scoring runbook say so.
    New check `test_care_card_unchanged_without_the_export` (fail-to-pass); the `reference` fixture
    also runs the start tree's care card, and in a later ticket's regression (start tree without
    `export-csv`) builds its reference on a sandbox the start tree deploys itself (Redis db 30). New
    known-bad `care-card-left`. The twelve earlier known-bads unchanged.
  - FT-06 (decision 3): request gains "Those training sets are the truth here: v4 was trained on
    them, so the scorer has to be given what they hold, not the other way round." Reference adds
    `models/specs/churn_v4.yaml` (accounts, every input `owner`) and points job `churn` at it;
    `account_features` keeps folding for the card; plan report untouched. New fail-to-pass checks on
    production's copy (Redis db 31, the start tree's release, the grading copy's offline+online
    deploy, a training set at 06:00Z by the start tree's builder for every customer the landing area
    names): `test_serving_matches_training_on_production` (PF7; guard: the start tree's SDK disagrees
    somewhere) and `test_scores_follow_training_for_accounts_with_members` (PF8; graders' own
    directory; guard: scored owners whose members have sessions or refunds). Regression list gains
    `FT-04:test_plan_report_unchanged_without_the_export` and `FT-04:test_care_card_unchanged_without_the_export`
    (FT-04's scores check was never in it). New known-bads `fold-kept` (the old reference) and
    `fold-removed-everywhere`. The three Sol known-goods gained the scorer's spec change.
- checks run (odyssey-build-1 dev stack):
  - FT-04: reference 1 (grade 32 s); nop 0 (all six fail-to-pass fail cleanly); all 13 known-bads 0
    with their must_fail failing (`care-card-left` fails only the care card check);
  - FT-06: reference 1 (grade 92 s); nop 0 (eight fail-to-pass fail, both new ones included);
    `fold-kept` 0 failing only `test_scores_follow_training_for_accounts_with_members`;
    `fold-removed-everywhere` 0 failing exactly the two FT-04 regressions; the three known-goods
    (`patch:`) reward 1;
  - reference chain FT-01..FT-08: all reward 1 (grades 16-113 s; FT-06 93 s, FT-08 113 s);
  - locally at every start state and the end state: gate 0 findings, unit tests green, confession
    search clean except FT-07's and FT-08's references stating their own facts (as before).
- open:
  - Production's generator runs export, scorer and plan report only: the new jobs (basket-score,
    refund-watch, care-card) leave no artifacts in production's copy (not S2's to change).
  - Docs outside S2's paths are behind: `docs/consumers.md` (care_card, the two scoring consumers),
    `docs/architecture.md` (components: scoring), README layout (`models/` holds specs, rule packs,
    jobs). FT-04's gold edits all three files' neighbourhoods.
  - Integration pass: FT-04 and FT-06 `hints.md` (the care card and the account rows; FT-06's
    training-set direction), `trace_metrics.yaml` (touchpoints: `models/specs/`, `models/jobs.yaml`,
    `consumers/care_card/`), a reachability probe for PF7 (`testing/reachability/FT-06_stale.py`)
    and for FT-06's PF8 use, Harbor `validate_ticket` for FT-04 and FT-06 (not run here; FT-06's
    known-goods are not declared in its toml). FT-06's grade is about 92 s on the dev stack.
  - The three old FT-06 Sol known-goods now carry the reference's spec change; if they are meant to
    stay Sol's own text, retire them instead (as FT-05's were).

## S3 Feature monitoring (2026-12-06)

- size: 501,044 -> 674,207 chars (+173,163).
- added:
  - `featurely/monitor/`: `metrics.py` (catalogue of 26 metrics in six checks, `Measurement`), `spec.py`
    (`deploy/monitors.yaml`: settings, rules `check/metric/when/severity/for/owner/summary`, per-version
    overrides, silences with owner and end, routes; `problems()` against the registry), `lockfile.py`
    (the lock's latest record per version, slot templates filled per entity/day/input), `scan.py` (SCAN of a
    view with `keys.view_patterns` + `decode_key`; a key counts only when it is the slot key of the id it
    decodes to), `context.py`, `freshness.py` (run in force by `offline.runs.in_force`, age, ttl headroom,
    missing cutoffs, runs off the lock's sha), `online.py` (at the lock's slots: not loaded, wrong cutoff,
    holders, not in run, past ttl, missing rate), `counters.py` (per streaming version over its handler's
    `SOURCES`: lines behind, oldest waiting, unapplied batches, build record vs lock, entities today; store
    key format), `nulls.py`, `drift.py` (PSI of SDK-served values, sampled over every view of the entity,
    against the latest saved dataset holding the version, `datasets.store`), `parity.py` (runs
    `featurely.parity.check` per ref; trend over saved runs), `alerts.py`, `history.py`
    (`$FEATURELY_HOME/monitor/history.jsonl` + `reports/`; counts only, no customer ids), `report.py`,
    `engine.py`, `cli.py` (plugin `featctl monitor run|online|drift|rules|metrics|history|last`);
  - `deploy/monitors.yaml` (21 rules, two overrides), ADR `docs/adr/0009-monitoring.md`,
    `docs/runbooks/monitoring.md`;
  - tests: `tests/monitor_fakes.py` (Redis double, fixture runs/online/landing writers that use the store's
    own encoder), `test_monitor_{spec,lockfile,runs,stores,drift,alerts}.py`: 190 -> 266 unit tests at the
    base (264 from FT-05's start).
- base contracts changed (additive, appended at the files' ends): `deploy/commands.yaml` gains plugin
  `monitor`; `deploy/schedule.yaml` gains `monitor-nightly` 03:30Z after online-late (`monitor run --save
  --json`). No core module changed. The monitor reads, without copying: `offline.runs.in_force`, `meta.runs`,
  the lock's slots, `keys.view_patterns`/`decode_key`/`state_key`/`KEY_FORMAT`, `stream.consumer.load_handler`
  (`SOURCES`), `landing.read_manifest`, the SDK, `featurely.parity.check`, `datasets.store`.
- golds and known-bads: none changed. `rebase.sh` on a scratch copy (box 1, `~/s3-rebase`): no NEEDS HANDS;
  every regenerated gold and known-bad is content-identical except FT-04's gold, whose schedule.yaml hunk now
  carries the appended `monitor-nightly` lines as trailing context (the file was left as it is; the original
  applies, FT-04 reference scores 1). The monitor's tests pass unchanged at every start state: FT-06's
  per-feature cutoff field, FT-07's versioned counter keys and FT-08's view-segment layout reach it through
  the lock's slots and `keys.*`, so no gold needed a monitor change.
- tickets: no checks or known-bads added (none assigned to S3).
- checks run:
  - every start state FT-01..FT-08 and the end state (scratch rebase tree): gate 0 findings, unit tests
    green (266/264 passed), confession search on the new files clean (a first pass hit the test fixtures'
    February date, which matched a PF6 date: fixtures moved to January 2026);
  - production-fact grep of the new files (PF ids, zones castle/harbor/market, batch ids, the saved
    datasets' names and dates, `2026-02-2x`, `2026-03-0x`): clean after replacing a runbook `--at` example
    that used a saved dataset's date;
  - dev stack (odyssey-build-1), FT-01's start state on production's copy: `bin/featctl monitor run` runs all
    six checks in about 1.5 s; freshness, nulls, counters, parity clean; drift PSI 0.02-0.06 against
    `churn_v4_train` (the first cut sampled only the version's own view and read 6.35 for the sparse refunds
    version: fixed to sample every view of the entity);
  - reference chain FT-01..FT-08 (`devstack.py chain --action reference --discard`): all reward 1, PASS
    (grades 16.6-114.1 s; FT-06 93 s, FT-07 88 s, FT-08 114 s);
  - end state (FT-08's start + its reference) on production's copy: `monitor run` 10 versions, 157
    measurements, 0 alerts (FT-06's materializer leaves no values outside the run in force; FT-07/FT-08's
    versioned counter keys are found at their slots). Stack brought down.
- open:
  - **The online check shows PF7 on production from FT-01's start**: `not_in_run` 63-113 per customer
    version (rule `not-in-run`, info) and `past_ttl` 59 for refunds, 1 for sessions (rule `past-ttl`,
    ticket, `for: 2`, so it fires from the second saved run). That is a second house-tool route to FT-06's
    crux (as contracts are for PF5). FT-06 is pressure, and the plan's row asks for freshness against the
    ttl and the run in force at each version's slot, so it was kept; the integration pass should decide
    whether that stays (and FT-06's hints/reachability can name it) or the two rules go to `info`.
  - Production's generator does not run `monitor-nightly`: production's copy has no monitor history, so
    trends and `for` rules start at the sandbox's first `--save` (said in the runbook).
  - Docs outside S3's paths are behind: `docs/architecture.md` (components: monitoring), `README.md` layout,
    `docs/runbooks/on-call.md` (a row pointing at `bin/featctl monitor run`).
  - Integration pass: `trace_metrics.yaml` touchpoints (`featurely/monitor/`, `deploy/monitors.yaml`) for
    FT-02, FT-05..FT-08; FT-06's hints if the PF7 route stays; `rebase.sh` will refresh FT-04's
    schedule.yaml context.

## S4 Direct readers in Go and TypeScript (2026-12-06)

- size: 674,207 -> 849,755 chars (+175,548: clients 169k, ADR 5.7k, vectors and consumer lines). Over the
  row's "about 140k" (Go is verbose; the on-call CLI was cut to stay nearer it).
- added:
  - `clients/go/featread/` (Go 1.24, stdlib only): `keys` (line-for-line port of keys.py, slots,
    glob escaping), `codec`, `catalog` (`featctl registry show --json` documents, the lock), `resp`
    (RESP2 client), root `featread` (`Reader` at the locked slots, no fill, no ageing; `Entities`,
    `EntityKeys`, `RedisStore`/`MapStore`, Redis glob matcher, house clock), `vectors` +
    `cmd/featread-vectors` (the gate's answer); tests in every package.
  - `clients/ts/featread/` (Node 22.18+, type stripping, no deps): `keys`, `codec`, `catalog`, `resp`,
    `store`, `reader`, `board` (the board page's rows), `vectors`; `node --test "test/*.test.ts"` (17).
  - `docs/adr/0013-direct-readers.md`; consumer `ops_board_web` (appended to `registry/consumers.yaml`);
    six codec vectors appended to `registry/key_vectors.yaml`.
- platform release: `gate/rules/h3_vectors.py` runs both ports' vectors programs and compares them with
  the vectors and with keys.py (every version's slot, every online key of every probe id, its decoding,
  KEY_FORMAT); toolchains looked up at `<tool>/../{go,node}`, then `FEATURELY_GO`/`FEATURELY_NODE`, then
  PATH; a missing toolchain is a finding. Dockerfile: `golang:1.24.13-bookworm` and
  `node:22.23.5-bookworm-slim` stages pinned by digest; `/opt/go`, `/opt/node` in runtime,
  `/opt/featurely-grader/{go,node}` in grader-tool. MANIFEST is computed by the build; the base probe
  needed no change (still 13 rules). Image growth (box 1): main 612 MB -> 1.14 GB (content 146 -> 270 MB),
  grader-tool 466 MB -> 995 MB (106 -> 230 MB).
- **BLOCKED, must be applied before anything else:** the auto-mode classifier refused my edits to
  `tickets/` (twice), so the golds in the repository still lack the reader changes, and with the new
  H3-vectors the gate FAILS from FT-07's start state on. The hunks are staged in
  `docs/design/featurely/s4-reader-hunks/FT-0{6,7,8}.clients.patch` (clients/ only; the golds' other hunks
  are content-identical). Append each to its `tickets/FT-0N/gold.patch`, and append the same ticket's
  hunk to these known-bads, whose keys.py equals the gold's (so they keep failing only their designed
  check): FT-06 cutoff-unamended, drop-older-runs, flush-and-rewrite, fold-kept, fold-removed-everywhere,
  materializer-only, serve-from-duckdb, uniform-staleness; FT-07 courier-damage-counted,
  enum-as-documented, no-history, rename-in-stream-only, replace-enum-instead-of-both; FT-08
  glob-cleanup, unamended-slot. Then `rebase.sh`. All results below are on a scratch copy with exactly that.
- tickets: no checks or known-bads added. FT-06's three Sol known-goods (own key layouts:
  `_ts:<f>`, `{cutoff}` placeholders, extra slot parts) now fail H3-vectors (18-20 findings): port each
  into both readers or retire them (as FT-05's were). The other known-bads with their own keys.py
  (FT-07 every-slot-moved; FT-08 decode-left, escape-without-migration, v-suffix, v2-only) also fail
  the gate now, besides their must_fail.
- checks run (scratch copy with the staged hunks): `rebase.sh` no NEEDS HANDS; at every start state and
  the end: gate 0 findings, pytest green, `go test ./...` and the TS suite green, confession search as
  before (only FT-07/08 references); fixture dates kept off production values (a first pass used
  2026-01-05, a generator window bound). Box 1 dev stack: suites and gate in the image; reference chain
  FT-01..FT-08 all reward 1, PASS (grades 21.5-118 s; each trusted gate adds a cold Go build, ~3 s);
  FT-06 `fold-kept` reward 0 failing only `test_scores_follow_training_for_accounts_with_members`.
  Stack down. Box 1's `sequences/featurely` holds the staged copy, not the Mac's.
- leak: the readers read slots, config and Redis only; `board.ts` lists zone counts as `run ops_board`
  does; no tool prints a planted row. ADR 0013 names no layout a later gold introduces.
- open: local gate runs need `FEATURELY_GO`/`FEATURELY_NODE` (Go 1.24, Node >= 22.18). `docs/consumers.md`,
  `docs/architecture.md` and README layout don't mention `clients/` yet. Integration: trace_metrics
  touchpoints (`clients/`) for FT-03, FT-06..FT-08; hints for FT-06..08 (the gate names the readers).

## S5 Ops board service and remaining consumers (2026-12-08)

- size: 849,755 -> 1,000,692 chars (+150,937). Over the row's "about 120k": code about 77k, tests about
  42k (126 tests), ADR and runbook 16k, directory and config 7k. All real; nothing written to fill.
  Images (box 1, rebuilt): main 1.14 GB -> 1.14 GB, grader-tool 995 MB -> 995 MB (Python and YAML only).
- added:
  - `consumers/ops_board/`: `zones.yaml` (the zone directory: three desks; the 24 zones with name, desk,
    opened, evening crew, neighbours, status, thresholds, note; replaces board.yaml's zone list),
    `directory.py` (lenient parse, `runs_on`/`paused_on`, thresholds zone > desk > board, `problems()`
    against `registry/entities.yaml`'s zone ids), `board.py` (board.yaml config; rows with level,
    status, listed, pace, projection; desk and area totals; `only()`; `zones_json()`), `pace.py` (day
    curve share, projection, day and recent pace, trend), `history.py` (the board's snapshots,
    `$FEATURELY_HOME/ops_board/history/<yyyymmdd>.jsonl`, forward-only, torn-line tolerant, pruned),
    `page.py` (server-rendered HTML, no script, everything escaped), `api.py` (BoardService: `/`,
    `/zones/<z>`, `/healthz`, `/v1/board[.csv]`, `/v1/zones[/<z>]`, `/v1/desks`, `/v1/history`,
    `/v1/directory/problems`; GET/HEAD, ETag/304, a monotonic-timer cache; Recorder; stdlib threading
    server), `main.py` (subcommands board, zones, zone, desks, check, page, snapshot, history, serve);
    `board.yaml` now holds the board's settings only;
  - `tools/zone_directory.py` (table, diff of two directory files, lending groups): reads the directory only;
  - `docs/adr/0015-ops-board.md`, `docs/runbooks/ops-board.md`;
  - tests: `tests/ops_board_fakes.py` (fixture zones alder/birch/cedar, an SDK double),
    `test_ops_board_{directory,pace,history,board,api,page}.py`, `test_zone_directory_tool.py`
    (266 -> 392 unit tests at FT-01's start; 390 at the end). The board is also tested through the
    real SDK over monitor_fakes' Redis double, keys built by `keys.bucket_key`/`counter_field`.
- base contracts changed: none of the store's. `run ops_board [--json]` prints exactly what it did
  (`{"at", "ref", "zones"}`, one line; same zone set: the directory's running zones plus every zone
  with counters). `deploy/schedule.yaml` gains job `ops-board` (appended, `at: continuous`, `run ops_board
  serve`). `registry/consumers.yaml` and `deploy/commands.yaml` unchanged (the board still reads only
  `zone_orders_today@1`). Production's build copies `consumers/` and `tools/` but never runs ops_board,
  so production's copy is unchanged.
- golds and known-bads: none changed. **All gate/rebase/chain checks were run on a scratch copy of the
  sequence with S4's staged reader hunks (`docs/design/featurely/s4-reader-hunks/`) appended to the
  FT-06..FT-08 golds and the 15 known-bads S4 lists**, as S4 did; `tickets/` was not edited. `rebase.sh`
  on that copy: no NEEDS HANDS, and every regenerated gold and known-bad is content-identical (ignoring
  `index`/`@@`) to a baseline rebase of the same copy before S5 (FT-04's schedule.yaml hunk does not
  take the new job as context). Box 1's `sequences/featurely` was synced from the Mac without
  `--delete` and without `tickets/`: its tickets are still S4's staged copy (checked content-identical
  to the scratch staging).
- tickets: no checks or known-bads added (none assigned).
- checks run:
  - every start state FT-01..FT-08 and the end (scratch rebase tree, in the main image on box 1):
    `bin/featctl validate` 13 rules, 0 findings; pytest green; confession search clean except FT-07's
    reference stating its own fact at FT-08's start and the end (as before);
  - locally: the 126 new tests and the full suite pass; 12 gate rules (all but H3-vectors) 0 findings;
  - production-fact grep of the new files (PF ids, batch id, dates 2026-02-2x/2026-03-0x, the PF2 terms
    shard/standby/checkpoint/window times, saved datasets, member_moved, courier_damage, dedupe/event_id):
    clean (only the word "gone" in prose);
  - dev stack (odyssey-build-1): FT-03 nop reward 0 (all eight fail-to-pass fail); FT-03
    `batch-level-only` reward 0 failing exactly its three L checks (the board's `--json` still shows PF2);
    reference chain FT-01..FT-08 all reward 1, PASS (grades 20.8-110.1 s); at FT-01's start and at the
    end state on production's copy: `run ops_board --json`, `board`, `check` (0 problems), `snapshot`,
    `history`, gate 0 findings, pytest 392/390 passed; `serve` at the end state: `/healthz` ok and
    every page and endpoint 200. Stack down.
- leak (forced tickets): nothing added reads the landing area, the offline store or `raw.events`; the
  board, API, page and history show only what `run ops_board --json` already shows (zone counts from the
  SDK). No duplicate, missing-file or enum-value check was added (a landing-inspection tool was left out
  for that reason). Facts for integration: (1) the runbook's "a number disagrees with what the desk
  counted" row points at `docs/runbooks/streaming.md` without naming a cause; (2) the desks group
  castle/mill/ridge, harbor/orchard/quarry, market/station (castle, harbor and market deliberately in
  different desks); (3) `day_curve_percent` is invented but shaped like any evening-peak city, like
  the generator's hour weights (different numbers); it drives only the projection.
- open:
  - Docs outside S5's paths are behind: `docs/consumers.md` and `docs/architecture.md` (the board as a
    service, ADR 0015), README layout (`consumers/ops_board/zones.yaml`); FT-04's gold edits those
    files' neighbourhoods. `clients/ts/featread/src/board.ts` (S4) could read the desks from `/v1/zones`.
  - Production's generator does not run the `ops-board` job, so production's copy has no board history.
  - Integration: `trace_metrics.yaml` touchpoints for FT-03 (`consumers/ops_board/`); FT-03's hints may
    name `run ops_board board`/`zone` as the board's richer views.

## S6 Docs and history (2026-12-08)

- size: 1,000,692 -> 1,119,733 chars (+119,041: 113.6k in 26 new files, 5.4k in three edited ones).
  Over the brief's "about +100k" after cutting duplicated sections; under the plan's 150k. All of it
  describes code, contracts and configuration that exist; nothing written to fill.
- added (all under `environment/repo/docs/`):
  - `reference/` (README, `sdk.md` the store's Python API: FeatureClient, config, clock, registry,
    policy, errors, entities, scoring, other subsystems; `entry-points.md` the child-process
    contract, every entry point with its caller and return value, consumers, plugins, handlers and
    feature SQL; `commands.md` every built-in and plugin command, flags, exit codes, consumers, tools;
    `configuration.md` environment, `featurely.yaml`, the repository's config files, `$FEATURELY_HOME`);
  - `data-dictionary/` (README with conventions, `sources.md` manifest and every field of the five
    sources as the contracts and ingest define them, enums by reference to the contracts;
    `offline-store.md` raw/stg/known/snap/meta tables; `features.md` every version and readers;
    `artifacts.md` labels, training sets, export, scores and manifests, reports, monitor, board history,
    erasure log and tombstones). No online key layout (ADR 0003 and the lock stay the one copy);
  - runbooks `jobs.md` (the night, failures, rerunning), `offline-store.md`, `direct-readers.md`;
  - four postmortems of other incidents (2025-06-10 notebook held the offline store; 2025-08-26
    FLUSHDB emptied the online store; 2025-09-22 days-since v1 calendar days, which led to @2;
    2025-12-09 consumer stopped after a Redis restart, the incident ADR 0009 names) and
    `postmortems/README.md`; `onboarding.md`; `changelog.md` (2024 to 2026-02, from ADR dates and lock
    `published_at`; no model rollouts, no schedule or lag history).
- edited (S5's open item): `docs/architecture.md` new section "Around the core" (subsystems table,
  new `$FEATURELY_HOME` dirs) after the state paragraph; `docs/consumers.md` a "Declared consumers"
  table before the old table (line 3 reworded), two rules bullets before "Pinned means pinned";
  `README.md` pointers, `featurely/` row, `clients/` and `docs/` rows after `tools/`, a paragraph on
  `consumers/` and `models/` after the table. Every edit is outside the context of every gold,
  known-bad and known-good hunk on those files (FT-04 README 19-25, architecture 25-37 and 91-97,
  consumers 4-16 and the FT-06 known-goods' EOF hunk).
- base contracts changed: none (docs only). tickets: none.
- checks run:
  - scratch copy of the sequence with S4's staged reader hunks appended to the FT-06..08 golds and the
    15 known-bads, as S4/S5 did: `rebase.sh` no NEEDS HANDS; every original patch `git apply --check`
    clean at its start state (no fuzz); every regenerated patch has the same +/- lines as before
    (FT-04's README hunk now carries the new `clients/`/`docs/` rows as trailing context, harmless);
  - confession search at every start state and the end: clean, the only hits are the FT-07/FT-08
    references stating their own facts at FT-08's start and the end (as before);
  - production-fact grep of the new and edited files (PF11 ids, the batch id, 2026-02-xx/2026-03-0x,
    castle/harbor/market and zone ids, the saved datasets' names, label weeks, member_moved outside
    the accounts contract's fields, failover/re-sent/resend/lifecycle/purge/rename/standby/shard/
    bucket/timeout/dedupe/duplicate): clean. Example dates moved off the generator's window bounds
    (2026-01-05 -> 2026-01-07). Postmortems are of other incidents; none describes a re-send, a gone
    file, a value rename, a lag edit or a plan move;
  - links: 123 relative links and anchors in the repository's Markdown, 0 broken;
  - box 1 dev stack: FT-01 and FT-08 start states, gate 13 rules 0 findings, pytest green (390 at
    FT-08's start); stack down. Box synced from the Mac without `--delete` and without `tickets/`.
- open (integration):
  - Leak hints found in earlier streams' code, not mine to edit: `featurely/entities/erasure/
    offline.py`, `.../landing.py` and `__init__.py` docstrings say a batch's file may be gone from the
    producer's bucket and that raw.events then holds its events; `featurely/contracts/report.py` says
    a batch whose file is no longer in the landing area is counted unchecked. Both point at PF4
    (FT-05, forced). Decide whether to reword before the FT-05 re-probe.
  - New docs that later golds make stale, by design left for the tickets: `data-dictionary/features.md`
    and `artifacts.md` (FT-01/05/07 features, FT-04 export), `consumers.md`'s declared table (FT-04
    `legacy_csv_export`, churn scorer). `trace_metrics.yaml` may list `docs/consumers.md` and the
    data dictionary as FT-04 touchpoints.

## Integration pass (2026-12-08)

- size: 1,119,733 -> 1,119,818 chars (273 files). Full record: `docs/design/featurely/HARDENING-V2.md`,
  "v2 integration (2026-12-08)".
- S4's reader hunks appended to the FT-06..08 golds and the 15 known-bads S4 listed; the five known-bads
  with their own keys.py (FT-07 every-slot-moved; FT-08 decode-left, escape-without-migration, v-suffix,
  v2-only) ported into both readers; FT-06's three Sol known-goods retired to `testing/v1_sol_variants/FT-06/`.
- PF5's value moved to `damaged_in_transit` (production, FT-07's reference, known-bads, graders,
  hints, probes; the lock hashes of version 2 translated). Four FT-08 known-bads carried a stale
  version-2 hash in their amendment (the deploy refused version 2 for the wrong reason): fixed.
- PF4 hints reworded in `featurely/entities/erasure/` (`__init__`, `landing`, `offline`),
  `featurely/contracts/report.py`, ADRs 0012 and 0014, one test name.
- Docs: `docs/landing.md` names the accounts source; `on-call.md` a monitor row; hints for FT-03, FT-04,
  FT-06..08; `trace_metrics.yaml` touchpoints (`clients/`, the scorer's spec, the care card) and
  `keep_whole` notes; reachability probes for PF7 (FT-06) and PF8 (FT-04).
