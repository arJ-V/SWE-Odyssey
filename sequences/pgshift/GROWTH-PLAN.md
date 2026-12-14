# pgshift growth plan (serial streams)

Target: `environment/repo` from 195k to about **950k characters** of hand-written Ruby, SQL, YAML and prose,
excluding `Gemfile.lock` and `db/schema_cache.yml` (design: `docs/design/pgshift/HARDENING-V2.md` 3.5; owner
decision 6: full size). Built by **six stream agents run one at a time**, in the order below, each about
125-155k, then one **integration pass** by the builder. Every stream logs to `sequences/pgshift/GROWTH-LOG.md`.

## Ground rules for every stream

- **Real, interlocked, not filler** (D6). Rails code a wholesaler's ordering team would have: called from a
  route, a job, a rake task or another service, and covered by a test. No padding, no near-copies.
- **No confessions, no planted state.** Nothing may describe production. Forbidden (case-insensitive,
  scanned by `rg -n -i -f GROWTH-FORBIDDEN.txt`, which stream 1 creates from this list): `unlogged`,
  `relpersistence`, `invoice_ledger`, `reporting.` (as a schema), `audit_feature_flags`, `hot-patch`,
  `hotpatch`, `touch storm`, `idle_in_transaction`, `connect_query`, `5 s`/`5 seconds` next to "idle",
  `DBA`, `drift`, `PR-2026-031`, the drift dates `2025-08-14`, `2025-10-06`, `2025-11-04`, `2026-02-19`,
  `2026-05-18`, and any production count (420 customers, 30,000 orders, 313k events). `contact_phone` may
  appear only as a column; no file may say it is redacted. No doc may describe the audit trail's format
  beyond ADR 0005's text. Postmortems describe *other* incidents only.
- **Production reads stay on the primary at the base.** Growth code that reads `customer_balances` reads it
  on the writing role (the base's default; `CustomerBalance.for` or a join in a primary-only path). Nothing
  new reads the cache on the replica: that would break production at the base (and is PS-03's and PS-07's
  crux, not a growth feature).
- **Do not touch what the tickets change** unless the row says so: `lib/shift/`, `lib/crateline/{actor,
  flags,locks,current,api_auth}.rb`, `app/models/concerns/auditable.rb`, `app/models/{customer,order,
  order_line,invoice,feature_flag,customer_balance,application_record}.rb` (new associations and scopes
  only, appended), `app/services/{statements/export,invoices/pdf,orders/*,credit/payment_import,
  warehouse/reservations}.rb`, `app/controllers/application_controller.rb`, `config/{application,database,
  processes}.yml|rb`, `db/audited_tables.yml`, `docs/adr/0001-0009`, `docs/runbooks/{release,month-end,
  replica,local-stack}.md`, `tools/shiftctl/lib/shiftctl/{rules,release,rehearse,util}*`, `tickets/`,
  `testing/`, `environment/platform/` (except `platform/production/generate.rb`, below). **Golds must keep
  applying**: after every change, each `tickets/PS-0N/gold.patch` applies to its start state (loop in the
  brief). If one cannot, stop and log it; do not edit golds.
- **Migrations**: new base migrations are `Shift::SafeMigration`s dated before 2026-11-01 with shift ids
  0029-0047 (stream ranges in the table), never touching a ticket's tables' existing columns. Each stream
  that adds tables also adds their production rows to `environment/platform/production/generate.rb` (a new
  method, called from `call`; realistic volume, seeded) and regenerates `db/schema_cache.yml` with
  `bin/shiftctl schema-cache --from-migrations`.
- **Audit registry**: a new table is either `by: app` in `db/audited_tables.yml` with `Auditable` (only if it
  holds business records a reader would audit) or not audited. Unaudited growth tables are listed in the
  log; PS-08's `TRAIL` and `test_unaudited_tables_stay_unaudited` are updated in integration.
- **Budgets** (ruling 8): base deploy at most 10 s; reset at most 15 s (snapshot at most 200 MB); PS-05's
  grading at most about 300 s. A stream that would exceed one stops and logs it.
- **Box:** odyssey-build-8, `~/SWE-Odyssey`, shared with cdcbridge (`~/SWE-Odyssey-cb`, Docker names
  prefixed `cb`): never touch those. Devstack name `gs<N>` (`--name gs<N>`). No model API calls, no git
  commits, no keys on disk, no self-matching `pgrep -f` wait loops.

## Streams, in build order

| # | Stream | Size | Owns (may create or edit) | Interlocks it plants | Done when |
|---|---|---|---|---|---|
| 1 | **Credit control and imports** | 135k | `app/services/credit/*` (new files; not `payment_import.rb`), `app/jobs/{dunning_letters,credit_holds,statement_reminders}_job.rb`, `app/controllers/api/v1/staff/{holds,dunning,payments}_controller.rb`, `app/services/imports/*` (ERP customers, price lists), `lib/tasks/{credit,imports}.rake`, models `DunningLetter`, `CreditHold`, `PriceList` (+ migrations 0029-0032), their tests, `GROWTH-FORBIDDEN.txt` | PS-04: dunning letters and the ERP import write and print the customer's **name** (must move to `trading_name`). PS-05: price-list import uses `insert_all`/`upsert_all` on products (app-audited: Auditable is skipped; it must record events through the existing path). PS-08: credit holds update `customers.status` with `update_all` (a write outside callbacks on an audited table). PS-03/PS-07: the staff aged-debt view reads `customer_balances` **on the primary** | 3-4 tables; deploy and `shiftctl verify` clean at the base; `shiftctl test` green; golds apply; log |
| 2 | **Warehouse and reporting** | 140k | `app/services/warehouse/*` (new files; not `reservations.rb`), `app/controllers/api/v1/staff/{waves,stock}_controller.rb`, `app/services/reports/*`, `app/controllers/api/v1/reports_controller.rb` (new actions only), models `PickWave`, `WaveLine`, `StockMovement` (+ 0033-0036), stock file import, tests | PS-02: wave sheets print each order's **notes** once PS-02 adds them (the sheet is a picking list: the reference must extend it). PS-05: pick waves take `Crateline::Locks.with_lock` in **web** (the session lock that the pool breaks), stock movements `update_all` (unaudited). PS-06: aged debt, sales-by-week and region reports are long `REPEATABLE READ` readers on the replica (they must survive a release or fall back). PS-08: waves and stock movements stay out of the trail | reports run on devstack against production in under 5 s each; verify, tests, golds; log |
| 3 | **Staff console and partner events** | 155k | `app/controllers/api/v1/staff/*` (new controllers: customers admin, keys issue and rotate, credit limits, orders), `app/services/partner_events/*`, `bin/partner-feed`, model `OrderEvent` (outbox, + 0037-0039), signed deliveries (a local mock receiver under `tools/partner-mock/`), tests | PS-02: the order-events payload carries **notes** for customers with `order_notes`. PS-03: a new key works at once (keys read on the primary); staff GETs follow read routing. PS-04: payloads carry **both** `name` and `trading_name` keys during the transition. PS-05: web emits `pg_notify` inside transactions; `bin/partner-feed` `LISTEN`s on the **session** pool. PS-08: `order_events` stays unaudited; key rotation is audited (`api_keys` stays out of the trail as today) | feed delivers to the mock on devstack; verify, tests, golds; log |
| 4 | **SDK gem and shiftctl** | 125k | `sdk/ruby/` as a gem (`crateline_client.gemspec`, `lib/`, `test/`, partner API reference), `tools/shiftctl/lib/shiftctl/{explain,audit,export,dev}*.rb` (new commands: `plan --explain` with each step's lock level, `audit` (a subject's trail), `export status`), `tools/shiftctl/test/` (Minitest with fixtures, no database) | PS-02: `Order#notes`. PS-03: the SDK's cookie jar decoy stays. PS-04: `Customer#trading_name` with `name` fallback. Every release ticket: `plan --explain` reads migrations as data (Prism), never the live database | `bin/shiftctl --help` lists them; `ruby tools/shiftctl/test/run.rb` and the gem's tests green in main; golds apply; log |
| 5 | **History and docs** | 130k | `db/migrate/` history (0040-0047: index work, product categories, delivery slots, depot regions; their tables in the generator), `docs/adr/0010-0014` (partner events, staff console, reporting, imports, SDK), `docs/runbooks/` (new files only: about 12), `docs/postmortems/` (5 incidents of other kinds: a deploy that ran migrations twice, a partner webhook storm, an expired TLS cert on the feed, a reprice that priced in pence, a stuck worker), `docs/api.md` (new sections only), `docs/architecture.md` (new sections only), CHANGELOG entries for the streams' features | Ledger: every new shift gets its ledger rows from the generator's real migration run (contiguous ids 0013-0047 with no gaps). ADRs cite real files. No doc states a production value or a drift item | every doc's file references exist; forbidden scan clean; snapshot rebuilt and within budget; golds apply; log |
| 6 | **Tests** | 120k | `test/` (models, services, API integration, the shift framework against `crateline_test`, jobs), `test/fixtures/` factories (no production data), `bin/shiftctl test` timing | Tests run only on `crateline_test` (migrations-only): they must never need a production object; none touches a crux | `bin/shiftctl test --setup` green in main in under 120 s; golds apply; log |

Sizes are targets (± 25k). Measure with `cd sequences/pgshift/environment/repo && git ls-files`-equivalent:
`find . -type f ! -name Gemfile.lock ! -name schema_cache.yml | xargs cat | wc -c` before and after.

## Stream-agent brief (paste for each stream; fill in N and its row)

> You are growth stream **N** of pgshift (`sequences/pgshift/`), building real repository content to the plan
> in `sequences/pgshift/GROWTH-PLAN.md`. Read first: the plan (all of it), `sequences/pgshift/GROWTH-LOG.md`
> (earlier streams and their hand-off notes), `docs/design/pgshift/HARDENING-V2.md` sections 2, 3.5, 4 and
> "v2 build", `docs/design/pgshift/SEQUENCE.md` ("Components at the base", "House mechanisms"), and the
> files your stream extends.
>
> Your row: **<paste the row>**. Stay inside the paths you own; the ground rules bind.
>
> **Rebase step (every stream, before you start):** the repo you extend is the current
> `environment/repo`; golds are patches against it plus earlier golds. Run the gold-apply loop once first
> and log the result, so a later failure is yours to explain.
>
> Work loop, after each coherent piece: rsync `sequences/pgshift/` to odyssey-build-8, then
> 1. `uv run --python 3.12 python scripts/atlas/devstack.py --name gs<N> up sequences/pgshift` (once; again
>    whenever `environment/` changes, which rebuilds the db image and its snapshot),
>    `... state sequences/pgshift PS-01 --discard`, `... sh sequences/pgshift -- bash -lc 'bin/shiftctl
>    verify && bin/shiftctl test --setup'`;
> 2. `bin/shiftctl schema-cache --from-migrations` if you added a migration (inside `sh`; copy the file back);
> 3. golds still apply: on a scratch git copy of the repo, for N in 1..8, `git apply --check` then `git apply`
>    `tickets/PS-0N/gold.patch` in order (if a gold's `db/schema_cache.yml` hunk is the only failure, log it:
>    integration regenerates caches);
> 4. `rg -n -i -f sequences/pgshift/GROWTH-FORBIDDEN.txt sequences/pgshift/environment/repo` is empty.
> Never edit `tickets/`, golds, graders, `testing/`, or `environment/platform/` beyond `production/generate.rb`.
>
> Log: append to `sequences/pgshift/GROWTH-LOG.md` one entry:
> `## Stream N: <name> (<date>)` with: files and characters added (`wc -c` before/after), tables and
> migrations added (shift ids), audited or not, generator rows added, snapshot size and reset/deploy time,
> verify and test results, golds that apply (all eight, or which fail at which hunk), interlocks planted
> (`file:line` of each consumer a ticket must keep whole, and which ticket), anything undone, hand-off
> notes. Then `devstack.py --name gs<N> down` and stop. Final report: the entry's summary in under 150 words.

## Integration pass (after stream 6; the builder)

1. **Golds and known-bads.** Rebase every gold, known-bad and known-good on the grown base (the workspace's
   rebase and `recache.py`); extend the references for the interlocks the log lists (PS-02 wave sheets and
   events; PS-04 letters, imports and payloads; PS-05 pick waves' lock, price-list writes, `pg_notify`;
   PS-08 credit holds' `update_all`, new unaudited tables). Regenerate every schema cache from migrations.
2. **Graders.** The deferred checks: PS-02 `test_wave_sheet_prints_notes`, `test_partner_events_carry_notes_by_flag`;
   PS-04 `test_names_shown_in_letters_and_events`; PS-06 `test_staff_report_answers_during_a_release` over
   the new reports; PS-08 `TRAIL`/unaudited lists. New known-bads per interlock (`wave-sheet-missed`,
   `payload-ignores-flag`, `letters-missed`, ...). `ps_lib.TABLES` for new tables.
3. **Validation.** `validate_ticket` for all eight (`ATLAS_HARBOR_SLOTS=6`), `validate_chain --offline
   --paired`, known-goods through devstack; timings against the budgets.
4. **Reachability** (`testing/reachability/run.sh`) on the grown base.
5. **Re-probe** every forced ticket with a pgshift-only `--out` (`scratchpad/ps/static_leak_v2`), normalising
   patches first (schema cache from migrations), `grade`, `table`, `testing/static_leak/RESULTS.md`.
6. **Hints**, `testing/trace_metrics.yaml`, README, `sequence.toml`, and HARDENING-V2's "v2 build" (sizes,
   timings, labels).
