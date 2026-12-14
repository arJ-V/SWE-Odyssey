# duckhouse growth plan (serial streams)

Target: `environment/repo` from about 176k to about **1.05 M characters** of hand-written dbt SQL, YAML, unit
tests, Python and prose (design: `docs/design/duckhouse/HARDENING-V2.md`, section 3.5; the "v2 build"
section says what the wall already added). Built by **six stream agents run one at a time**, in the order
below, about 150k each, then one **integration pass** by the builder. Every stream logs to
`sequences/duckhouse/GROWTH-LOG.md`. Measure with
`find sequences/duckhouse/environment/repo -type f -not -path '*/target/*' -not -name '*.csv' | xargs cat | wc -c`.

## Ground rules for every stream

- **Real, interlocked, not filler** (D6). Every model is read by a mart, an export, an exposure, a test or
  another model; every macro is called; every doc cites real files. No generated padding, no copies of a
  model with names changed and nothing else different. A dbt project for a mid-size B2B company: about 260
  models in all is the scale to aim at.
- **The house rules hold at every commit.** `bin/ducklint check` (the packaged linter: layers, vendor reads,
  grain tests, contracts, metrics, the close, hooks) and `bin/dh build` pass at the base. Every finance model
  that reads a closed relation carries its `dh_close_reconciles` test (H5). New models declare `meta.grain`
  and its `dh_grain` test; facts and finance marts have enforced contracts.
- **The closes must still sign.** `environment/platform/seedgen/close.py` builds the base repository four
  times over cut drops, and `history.py` replays production with it, then runs one full build: any model that
  fails on a September cut of the drops, or over the 35-day landing, breaks the image build. Run the image
  build (below) after every coherent piece.
- **No confessions, no planted state.** Nothing may describe production or a planted fact. Forbidden in
  any new file (the base probe's needles and the L facts): `orig_ref`, `org_directory`, `SUB-215`,
  `SUB-210`, `SUB-220`, the words `addon` and `vat` (`\baddon\b`, `\bvat\b`), `2026-08-17`, `2026-09-07`, `2026-09-15`, `2026-09-30`,
  `2026-10-12`, `2026-10-17`, `2026-10-18`, `2026-10-23`, `2026-10-24`, `2026-10-25`, `2026-10-26`,
  `RB-001983`, `RB-004702`, `RB-001832`, `RB-005140`, `cus_1eefcd13`, `inv_10190`, any id `9000NN`,
  `truncat`, `shrink`, `renumber`, `reassign`, `incomplete`, `relink`. Postmortems describe *other*
  incidents only.
- **Do not touch what the tickets change.** Golds and known-bads must keep applying to their start states:
  run `bash sequences/duckhouse/testing/golds_apply.sh` after every change (it checks every gold and every
  known-bad, in chain order). Paths the tickets edit (never edit them; add new files beside them):
  `models/exposures.yml`, every `_*__models.yml` and `_*__sources.yml` that exists today, `models/intermediate/
  int_revenue__*`, `int_accounts__crosswalk.sql`, `int_subscriptions__periods.sql` (DH-01's), `models/marts/
  core/*`, `models/marts/exec/*`, `models/marts/finance/*` (existing files), `models/metrics/*` (existing
  files), `models/legacy/*`, `models/staging/{tallybird,rookbook,siskin,finance_close}/*` (existing files),
  `macros/legacy/`, `tests/generic/dh_close_reconciles.sql`, `ducklint.toml`, `dbt_project.yml`,
  `docs/adr/0001-0008`, `docs/metrics/definitions.md`, `docs/runbooks/{account-merges,nightly-runs,
  releases}.md`, `releases/`, `dh/{release,backfill,deploy,ledger}.py`. New YAML goes in new files
  (`_<area>__models.yml` per new folder). If a stream cannot avoid one of these, it stops and logs it.
- **Budgets** (ruling 8; the integration pass measures, every stream watches): a graders' full build at most
  **45 s** on 2 CPUs (today about 15 s; measure with `dh dev-warehouse` on the devstack, `time`), the base
  deploy (`bin/dh deploy --all` from production) at most **90 s**, the image's platform-data stage at most
  **12 min** on the box. DH-08's grading (today 301 s) must stay near 5 minutes: the integration pass moves
  the graders to selected subgraphs, so every new subsystem must build with `--select +<its marts>` alone.
- **ADR numbers** 0009-0014 are allotted below; ticket references may add none.
- **Box:** odyssey-build-6, `~/SWE-Odyssey`. rsync `sequences/duckhouse/` (and nothing else) before running
  anything. No model API calls, no git commits, no keys on disk, no self-matching `pgrep -f` wait loops.

## Streams, in build order

| # | Stream | Size | Owns (may create) | Interlocks it plants (the base must be right; the ticket's change must make them need work) | Done when |
|---|---|---|---|---|---|
| 1 | **Revenue movements** | 150k | `models/finance/movements/` (MRR and ARR movements: new, expansion, contraction, churn, reactivation; NRR and GRR; logo and revenue cohorts; about 30 models), `_movements__models.yml`, unit tests, ADR 0010 (movements), a data dictionary | **DH-03**: churn is `case status when 'deleted'` on `dim_accounts__history` (a merge, once DH-03 adds status `merged`, must not be churn; ADR 0010 says "a merge is not churn; the survivor carries the revenue"). **DH-06**: closed months read `mtr_mrr` (signed MRR once DH-06 serves it), movements by plan use our plan codes. **DH-08**: movements read accounts through the crosswalk and the history, so a survivor must not show as new (ADR 0010 states closed MRR is reported under today's accounts) | builds over the landing and at each close cut; `dh build --select +<movements>` under 10 s; golds apply; log |
| 2 | **Receivables, deferred revenue and exports** | 150k | `models/finance/receivables/` (`int_ar__*`, `mart_finance__ar_aging`, `mart_finance__deferred_revenue`, collections), `exports/*.yml` 2-9 with `dh/export.py` support for new formats, ADR 0011 (receivables) and ADR 0013 (export contracts) | **DH-02**: AR reads invoices' latest revision and lines through `int_revenue__lines` (one row per line once DH-02 fixes staging). **DH-05**: receivables' credits and the board-pack export (`exports/board_pack.yml`) read `legacy_revenue_rollup` **by name** (so `rg legacy_revenue_rollup` finds both at DH-05's start; DH-05 must rewire them). **DH-06**: the finance workbook feed export sends finance's codes back; at the base it maps through a column a stream may not invent: leave the feed reading our plan codes, the integration pass makes DH-06's reference map them by the month's code. **DH-03/DH-08**: the CRM export carries living accounts (`status <> 'deleted'` at the base; must exclude `merged` after DH-03) | as stream 1, plus every export runs in `dh deploy --component exports`; log |
| 3 | **Product analytics** | 150k | `models/product/` (users from Siskin `user_id`, sessions, feature adoption, workspace activity, DAU/WAU/MAU, funnels; about 34 models), ADR 0012 (product model) | **DH-04**: sessions and adoption key on `event_id` from `fct_product_events` (right while the fact keys on `event_id`; DH-04's change of key to `(org_id, event_id)` makes them double count: ADR 0012 says consumers key on the fact's grain). **DH-07**: workspace activity reads the fact's stored `account_id` (DH-07 must make it read attribution at build time, as the metric does). Every product model reads the fact, never `stg_siskin__events` (the landing holds five weeks; production's history is in the fact) | as stream 1; `dh build --select +<product marts>` under 15 s on production's copy; log |
| 4 | **Customer health, sales operations, support** | 145k | `models/cs/` (`mart_cs__health_scores`, account 360, churn risk), `models/sales/` growth (`mart_sales__territory_history`, ownership periods, quota attainment on MRR), `models/support/` growth (SLA breach history, backlog aging, agent workload) | **DH-07**: health scores read weekly activity per account (must follow DH-07's attribution). **DH-08**: one row per living account (survivors), territory history without a gap at a merge (ADR 0006's periods). **DH-03**: territory periods read `status`. Support has none (navigation cost only) | as stream 1; log |
| 5 | **Production tooling and data quality** | 150k | `dh/` new modules only (`freshness.py`, `audit.py`, `lineage.py`, `explain.py`, a `dh test` wrapper) with `tests/dh/` (pytest, no network); dbt unit tests (`unit_tests:` in new YAML files) for core and finance models; source freshness on the sources (new YAML beside the existing ones is not possible: put freshness in `models/quality/_freshness__sources.yml` as separate source definitions only if ducklint allows, else in `dh/freshness.py`); the `audit` schema's views; ADR 0014 (data quality) | **All tickets**: unit tests on models a ticket changes must be updated by the ticket, not deleted (ducklint `H3-test`). `dh lineage <model>` and `dh explain` make consumers easy to find, for both arms. Nothing here may change `release.py`, `backfill.py`, `deploy.py` or `ledger.py` (the graders run the start tree's copy) | `pytest tests/dh` green in `main`; `bin/dh build --select test_type:unit` green; golds apply; log |
| 6 | **Docs** | 130k | `docs/adr/0009` (data retention and privacy), `docs/runbooks/` (new files only: on-call, onboarding a vendor feed end to end, a restatement, export contracts, cost), `docs/postmortems/` (five *other* incidents: a Plover API change, a dbt upgrade, an FX seed typo, a CRM export outage, a disk-full nightly), `docs/dictionary/` (one per mart), `docs/architecture.md` (new sections after the existing ones), a glossary | Docs cite real files; runbooks are rules, not step lists; no doc names a production value or a planted fact | every file reference resolves; forbidden-string scan clean; log |

Sizes are targets: 150k ± 25k per stream (stream 6 130k). Running total after stream 6: about 1.05M.

## Stream-agent brief (paste for each stream; fill in N and its row)

> You are growth stream **N** of duckhouse (`sequences/duckhouse/`), building real repository content to the
> plan in `sequences/duckhouse/GROWTH-PLAN.md`. Read, before writing anything: the plan (all of it),
> `sequences/duckhouse/GROWTH-LOG.md` (earlier streams' entries and hand-off notes),
> `docs/design/duckhouse/HARDENING-V2.md` sections 2, 3.5 and 4 and "v2 build", the repository's `README.md`,
> `docs/architecture.md`, `docs/conventions.md`, `docs/ducklint.md`, ADRs 0001-0008, and the models your
> stream reads.
>
> Your row: **<paste the stream's row>**. Stay inside the paths you own; the ground rules bind.
>
> Work loop: write in `sequences/duckhouse/environment/repo/`; after each coherent piece:
> 1. `bash sequences/duckhouse/testing/golds_apply.sh` (every gold and known-bad still applies; if one does
>    not, undo the change that broke it; if it cannot be avoided, stop and log the file and hunk);
> 2. rsync the sequence to odyssey-build-6, then on the box:
>    `uv run --python 3.12 python scripts/atlas/devstack.py --name gs<N> up sequences/duckhouse` (rebuilds the
>    images when the repo changed: this runs the closes and the production replay over your models),
>    `... --name gs<N> state sequences/duckhouse DH-01 --discard` (the base, restored from production and
>    deployed), `... --name gs<N> sh sequences/duckhouse -- bin/ducklint check`, `... -- bin/dh build`, and
>    `... -- bash -c 'time bin/dh dev-warehouse'` (the build budget);
> 3. your stream's own tests;
> 4. the forbidden-string scan: `rg -n -i -f <the list in the ground rules> sequences/duckhouse/environment/repo`.
> Never edit `tickets/`, golds, known-bads, graders, `testing/` (except running it), `environment/platform/`,
> `environment/ducklint/` or the paths the ground rules reserve. No commits, no model API calls, no keys on
> disk; wait with bounded loops, never `pgrep -f` loops.
>
> Log: append one entry to `sequences/duckhouse/GROWTH-LOG.md`:
> ```
> ## Stream N: <name> (<date>)
> - Built: <folders and files>; characters <before> -> <after> (+<added>); models <before> -> <after>
> - Builds: ducklint <ok>, dh build <ok>, dev-warehouse <s>, deploy --all <s>, image build <min>
> - Golds: golds_apply.sh <all ok | which ticket, which file and hunk>
> - Interlocks planted: <ticket>: <file:line of the consumer> (<what the ticket's change will require>)
> - Rebase needed in integration: <gold or known-bad, and why> (none, normally)
> - Undone: <...>
> - Hand-off: <notes for the next stream>
> ```
> Then bring your devstack down (`... --name gs<N> down sequences/duckhouse`) and stop. Your final report: the
> log entry's summary in under 150 words.

No per-stream rebase of golds is expected: streams only add files, and `golds_apply.sh` holds every gold and
known-bad to its start state. A stream that must touch a reserved file records the hunk in "Rebase needed",
and the integration pass carries it.

## Integration pass (after stream 6; the builder)

1. **Golds and known-bads.** Rebase anything the log lists (`git apply -3` on a stacked tree, then by hand).
   Extend the references for the interlocks: DH-02 (AR reads the fixed lines), DH-03 (movements' churn,
   the CRM export's filter, territory periods), DH-04 (sessions and adoption keyed on the fact's grain), DH-05
   (receivables' credits and the board-pack export off the rollup), DH-06 (the finance feed maps our plans to
   the code in force on the month's signing day; movements on closed months), DH-07 (workspace activity and
   health scores read attribution), DH-08 (movements, receivables, health, territory, CRM export under
   survivors). Every reference keeps its release steps' numbers (0012, 0013).
2. **Graders and known-bads.** The design's growth checks (HARDENING-V2.md section 4): DH-02
   `test_ar_aging_counts_corrected_invoices_once`; DH-03 `test_movements_do_not_count_a_merge_as_churn`,
   `test_crm_export_skips_merged_accounts`, `test_territory_history_has_no_gap_at_a_merge`; DH-04
   `test_adoption_counts_each_event_once`; DH-05 `test_receivables_credits_follow_reissue`,
   `test_board_pack_export_reads_the_metric`; DH-06 `test_finance_feed_uses_the_months_codes`,
   `test_movements_by_plan_on_closed_months`; DH-07 `test_health_scores_follow_attribution`; DH-08
   `test_survivor_is_not_a_new_customer_in_movements`, `test_crm_export_has_no_merged_account`; each with its
   known-bads from the design. **Grading time:** move `dh_lib.build()` and the nightly world to
   `--select` of each ticket's marts and their consumers, share one full build per grading run, and keep
   DH-08 near 300 s.
3. **Validation.** `compile_atlas.py check`; DHP-1 (refresh `seed_manifest.json` if the generator changed);
   gate mutations; `validate_ticket --offline` for all eight (`ATLAS_HARBOR_SLOTS=8`); then `validate_chain
   --offline --paired`. Measure setup and grading time per ticket against the budgets.
4. **Reachability probes** (`testing/reachability/run_all.sh`).
5. **Re-probe** the forced tickets: `static_leak_probe.py prepare sequences/duckhouse DH-02 DH-04 DH-05 DH-06
   DH-07 --runs 3 --out <scratch>/dh-v2/static_leak_v2 --trees <scratch>/dh-v2/static_leak_v2_trees` (a
   duckhouse-only `--out`), probers by the coordinator, then renumber each patch's new `releases/` steps to
   the next free numbers on the start state's ledger (recorded in RESULTS), `grade` on the box, `table`, and
   `testing/static_leak/RESULTS.md`. Relabel any leak.
6. **Hints** (`tickets/*/hints.md`) with the grown consumers named, `testing/trace_metrics.yaml`
   touchpoints, `sequence.toml`, README, and the "v2 build" record in HARDENING-V2.md (sizes before and
   after, timings, labels).
