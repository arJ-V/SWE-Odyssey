# pgshift growth log (sequences/pgshift/GROWTH-PLAN.md): one entry per stream, appended
## Stream 4: SDK gem and shiftctl (2026-12-09)

Run in parallel with stream 1 (order exception: disjoint paths), devstack `gs4` on odyssey-build-8.

**Box copy is ahead of the Mac.** From about 10:50 EST the Mac's ~/Documents was blocked by macOS privacy
access, so this stream's files exist only on odyssey-build-8 (`~/SWE-Odyssey/sequences/pgshift/`, and a
staging copy in the session scratchpad `.../scratchpad/stage/`). `sequences/pgshift/` must be synced back
from the box to the Mac (box to Mac, no `--delete`) before anything else runs from the Mac. Exclude the
root-owned `environment/repo/log/` and `environment/repo/tmp/` (bootsnap cache) found on the box: they are
run-time output in the repository and must not reach the Mac or the base.

**Summary.** `sdk/ruby` is now the `crateline_client` gem: gemspec, a client with resources, models, typed
errors, a cookie jar, pages, a partner API reference and 71 Minitest tests. shiftctl gains `plan --explain`
(each step's lock level, read with Prism from the migration text), `audit`, `export status|check` and
`dev keys|drop-test`, plus 72 database-free tests with a fixture repository. No migrations, no tables and
no generator rows. Verify is clean, both suites are green in main, all eight golds apply, and the
forbidden scan of these paths is empty.

**Rebase step.** At 10:35 EST, before any change, all eight golds applied in order to the Mac copy of the
base (195,003 characters).

**Files and characters** (`find ... | xargs cat | wc -c`):
- `sdk/ruby/`: 2 files, 3,447 characters before; 28 files, 80,829 after.
  - `crateline_client.gemspec`, `Rakefile`, `README.md` (rewritten), `CHANGELOG.md`, and
    `docs/partner-api.md` (the customer-key part of `docs/api.md`, with the gem call for each endpoint).
  - `crateline_client.rb`: now a shim that loads the gem.
  - `lib/crateline_client.rb` and `lib/crateline_client/{version,errors,cookie_jar,transport,connection,model,models,page}.rb`.
  - `lib/crateline_client/resources/{base,customers,products,orders,invoices,audit_events,reports,staff}.rb`.
  - `test/{run,test_helper,connection,errors,cookie_jar,models,orders,resources,pagination}_test.rb`
    (`run.rb` and `test_helper.rb` without the suffix).
- `tools/shiftctl/`: 20 files, 57,805 characters before; 56 files, 145,122 after.
  - New in `lib/shiftctl/`: `explain.rb`, `explain_locks.rb`, `explain_sql.rb`, `audit.rb`, `export.rb`.
  - Extended: `lib/shiftctl/dev.rb` (`dev keys`, `dev drop-test`).
  - New tests: `test/{run,test_helper,explain_test,explain_sql_test,locks_test,audit_test,export_test,gates_test,cli_test}.rb`.
  - New fixtures: `test/fixtures/repo/` (9 migrations, a framework stub, registries, process
    environments and development keys, all invented).
- Net: about +165k characters in 84 files under these two paths. That is about 15k above the row's
  125k ± 25k, mostly tests.
- **Edit outside the row's paths:** `tools/shiftctl/lib/shiftctl/cli.rb`, the entry point's command table.
  It gains three `require_relative`s, four USAGE lines and three dispatch lines: `plan --explain` routes
  to `Explain.run` (so `plan.rb` is untouched), plus `audit` and `export`. No ticket gold touches `cli.rb`.

**Tables, migrations and generator.** None. Nothing is audited. No snapshot change, so reset and deploy
time are as before: devstack `gs4` reset 5.65 s and deploy 0.93 s at PS-01's start state, base plus
stream 1 at 10:58.

**Results:**
- `bin/shiftctl verify`: 9 rules, 0 findings.
- `ruby tools/shiftctl/test/run.rb`: 72 runs, 0 failures, in main. It re-executes itself with
  `--disable-gems`, so tests use Ruby's own Prism 1.x as `bin/shiftctl` does. It also passes on a copy
  with all eight golds applied: its real-tree tests explain every migration, the golds' too.
- `ruby sdk/ruby/test/run.rb`: 71 runs, 0 failures, in main.
- `bin/shiftctl test --setup` (the app's suite, not this stream's): 71 runs, 1 failure. The failure is
  `OrdersApiTest#test_a_customer_key_sees_only_its_own_orders` (test/api/orders_test.rb:16). It
  reproduces on a rerun and touches nothing in `sdk/` or `tools/`, so stream 1 should look at it: it
  appeared alongside stream 1's new tests and fixtures in `test/`.
- Golds: all eight applied in order, at 11:00 EST, to the box copy (base plus stream 1 plus stream 4).
  Between 10:58 and 11:00, one devstack `sh` refused to start because PS-02's gold failed at
  `db/schema_cache.yml:433`, a stream 1 cache change. By 11:00 it applied again.
- Forbidden scan of `sdk/` and `tools/` (`grep -rniE -f GROWTH-FORBIDDEN.txt`, since `rg` is not
  installed on the box): empty. Over the whole repository the scan matches only binary bootsnap files
  under the stray `environment/repo/tmp/`.

**Interlocks planted** (consumers a ticket must keep whole or extend; integration may add checks):
- PS-02, notes. The SDK's `Order` declares no `notes`. The API's `notes` key is still readable as
  `order["notes"]`.
  - `sdk/ruby/lib/crateline_client/models.rb:63` (`class Order`): a ticket adds `attribute :notes`.
  - `resources/orders.rb:28` (`create(reference:, customer_id:)`) and `place` take no `notes:`.
  - `docs/partner-api.md` section 7 lists the order fields.
- PS-04, trading name. The SDK reads the customer's name from `name` everywhere. During and after the
  rename the API sends both keys, so the SDK should gain `trading_name` with a fallback to `name`.
  - `models.rb:6` (`CustomerRef#name`), `:17` (`Customer#name`), `:33` (`display_name`), `:38` (`ref`).
  - `models.rb:80` and `:103` (`Order#customer_name`, `Invoice#customer_name`).
  - `resources/customers.rb:7` (`FIELDS`, the PATCH whitelist, includes `name`).
  - `docs/partner-api.md` section 5.
- PS-03, cookie jar decoy, kept:
  - `sdk/ruby/lib/crateline_client/cookie_jar.rb`.
  - `connection.rb:74` stores cookies and `:103` sends them back.
  - README: "kept and sent back, as a browser would".
- Every release ticket: `plan --explain`.
  - It numbers steps as SafeMigration does, reading `STEP_METHODS` from `lib/shift/safe_migration.rb`
    and the public helpers from `lib/shift/helpers.rb`, so a ticket's new helper is numbered with lock
    "unknown" until `explain_locks.rb` `LockRules.rule` knows it.
  - It never queries the catalog. It reads `schema_migrations` only for the pending set, like `plan`.
    `--applied`, `--all` or named versions need no database.
  - On PS-04's gold contract it reports ACCESS EXCLUSIVE for steps 1, 2 and 4, and "unknown" for the
    `DO` block.

**Deliberately left out:**
- An `audit summary` (events per table) was written and then removed: one command would list every
  audited table in production's trail, a cheap discovery path for PS-08's flags fact.
- `explain` says nothing about replica behaviour (PS-06's mechanism stays the agent's own knowledge).

**Undone, and hand-off:**
1. Integration: the PS-02 and PS-04 gold and known-good references should extend the SDK as listed
   above.
2. Integration: consider `test_sdk_*` checks in the PS-02 and PS-04 graders.
3. `docs/adr/0014` (stream 5) should cite `sdk/ruby/docs/partner-api.md` and
   `crateline_client.gemspec`.
4. Stream 6: `bin/shiftctl test` does not run `tools/shiftctl/test` or `sdk/ruby/test`. Each runs with
   its own `ruby .../test/run.rb` (under 0.1 s each).
5. The devstack working tree `/tmp/odyssey-devstack/gs4/app` became root-owned after the first `sh`. It
   goes with `down`.
6. Sync the box copy back to the Mac (above).

## Stream 1: Credit control and imports (2026-12-09)

**Where the work is.** The Mac's `~/Documents` lost privacy access at about 10:50 EST. From then on, stream 1 worked in a
scratch copy and pushed only its own paths to box 8. **The box copy of `sequences/pgshift/` is ahead of the Mac.** Sync it
back from the box to the Mac before anything else touches the Mac copy. Five early migration drafts may also have been
written to the Mac's `environment/repo/db/migrate/` before access was lost (`20260511090000_create_credit_holds.rb`,
`20260511090100_fill_credit_holds.rb`, `20260608090000_create_dunning_letters.rb`, `20260713090000_create_price_lists.rb`,
`20260720090000_index_unmatched_payments.rb`). The box versions are the final ones.

**Rebase step.** Before any change, all eight golds applied to the base in order.

**Size.** `environment/repo` (without `Gemfile.lock` and `db/schema_cache.yml`) went from 195,003 to 315,789 characters
(+120,786; 49 new files plus `config/routes.rb`). `environment/platform/production/generate.rb` went from 31,601 to 38,548
characters (+6,947). Stream total: about 127.7k characters.

**Files.**
- Models: `app/models/{credit_hold,dunning_letter,price_list,price_list_item}.rb`.
- `app/services/credit/`: `holds`, `hold_review`, `open_invoices`, `aged_debt`, `dunning`, `statement_reminders`,
  `letter_text`, `letter_printing`, `payment_allocation`, `limit_review`, `dunning_report` and `account_statement`.
  `payment_import.rb` and `refresh_balances.rb` were not touched.
- `app/services/imports/`: `csv_file` (a small RFC 4180 reader and writer, because the bundle has no csv gem),
  `erp_customers`, `erp_holds_export`, `price_list` and `price_list_apply`.
- Jobs: `app/jobs/{dunning_letters,credit_holds,statement_reminders}_job.rb`.
- Controllers: `app/controllers/api/v1/staff/{holds,dunning,payments}_controller.rb`.
- Routes: `config/routes.rb` gained staff routes only, all under `staff`:
  - holds: index, update, `review`, `release`, and `POST customers/:id/holds`;
  - dunning: index, show, `preview` and `pdf`, `dunning/statement/:customer_id` and `aged_debt`;
  - payments: index, `suggestions` and `allocate`.
- Rake: `lib/tasks/credit.rake` and `lib/tasks/imports.rake`.
- Tests: `test/support/credit_helpers.rb`; `test/models/{credit_hold,dunning_letter,price_list}_test.rb`;
  `test/services/credit/{holds,hold_review,dunning,letter_text,aged_debt,payment_allocation,reviews}_test.rb`;
  `test/services/imports/{csv_file,erp_customers,price_list}_test.rb`; `test/api/staff_credit_test.rb`;
  `test/jobs/credit_jobs_test.rb`.
- `sequences/pgshift/GROWTH-FORBIDDEN.txt`.

**Tables and migrations.** All four new tables are unaudited and are not in `db/audited_tables.yml`. PS-08's `TRAIL` and
unaudited lists need them in integration.

| Shift | Migration | What it does |
|---|---|---|
| 0029-credit-holds | `20260511090000` (expand) | Creates `credit_holds`, with a partial unique index allowing one open hold per customer |
| 0029-credit-holds | `20260511090100` (backfill) | Gives each customer already on hold a `legacy` hold |
| 0030-dunning-letters | `20260608090000` | Creates `dunning_letters` |
| 0031-price-lists | `20260713090000` | Creates `price_lists` and `price_list_items` |
| 0032-unmatched-payments | `20260720090000` | Concurrent partial index on `payments(received_on) WHERE invoice_id IS NULL`. Only an index; no column of `payments` changes |

**Generator.** `credit_control` and `price_lists` are called from `call` after `balances`. Each part has its own seeded
`Random`, so every row generated before is unchanged and the audit trail gains no events. It writes:
- 14 credit holds, one per on-hold customer (5 `legacy`, as shift 0029's backfill would have written them);
- 1,984 dunning letters from weekly Monday runs, 2026-06-15 to 2026-11-30, following `Credit::Dunning`'s rules;
- 2 price lists: PL-2026-10, applied (221 items, the October price changes the trail already shows), and PL-2027-01, a
  draft (219 items including 6 new products, effective 2027-01-04);
- 440 price-list items in all.

Sequences are set for the new tables, and `report` counts them.

**Snapshot and timings.** The production dumps total 13.4 MB (`audit.dump` 8.3 MB, `crateline.dump` 5.8 MB). Reset took
5.65 s, deploy 0.91-0.93 s, `state PS-01` 10.6 s. Against production on devstack, the slowest service was 0.29 s
(dunning plan) and the slowest staff GET was 0.19 s (`dunning/preview`).

**Verify and tests.** `shiftctl verify` reported 9 rules and 0 findings. `shiftctl test --setup` ran 78 tests with 1
failure: `test/api/orders_test.rb:16`, "a customer key sees only its own orders". It fails the same way on a base-only copy
with every stream 1 file removed, so it was already broken at the base. The test expects committed ALD-0001 orders through
the replica, and a fresh migrations-only `crateline_test` has none. I left it for stream 6. The other 77 tests pass,
including all of stream 1's.

**Golds.** All eight apply in order on the final tree with the base `db/schema_cache.yml`.

`shiftctl schema-cache --from-migrations` was run, and the regenerated cache (with the four tables) is kept at box
`~/gs1/schema_cache.gs1-regenerated.yml`. It was **not** committed to the base, for two reasons:
- with it in place, the `db/schema_cache.yml` hunks of PS-02, 03, 04, 06 and 08 fail;
- `devstack up` then refuses the sequence.

The base cache was restored. For about 5 minutes (about 16:00-16:05 UTC) the shared box copy held the regenerated cache,
so a `devstack up` started in that window would have refused. Without the cache, the app reads the new tables' columns
from the database at run time, which works. Integration regenerates every cache.

**Interlocks planted** (consumers a ticket must keep whole):
- **PS-04 (`name` to `trading_name`):**
  - `app/services/credit/letter_text.rb:36`: dunning letters print `@customer.name`;
  - `app/services/credit/account_statement.rb:25,38`: the statement of account, as JSON and PDF;
  - `app/services/imports/erp_customers.rb:75`: the ERP import writes `name:` from `trading_name`;
  - `app/services/imports/erp_customers.rb:67,95,98`: it prints the name in its report;
  - name readers in `credit/dunning.rb:23`, `credit/aged_debt.rb:52`, `credit/hold_review.rb:41` (`customers.name`),
    `credit/limit_review.rb:55` and `lib/tasks/credit.rake:39,65,77,90`;
  - `test/services/credit/letter_text_test.rb` asserts `c.name` in the letter.
- **PS-05:**
  - `app/services/imports/price_list_apply.rb:62` uses `Product.upsert_all` and line 79 `Product.insert_all`. Both skip
    Auditable, so events are written with `AuditEvent.record_all!` using the run's actor (lines 63 and 81).
  - `credit/dunning.rb:62` and `credit/statement_reminders.rb:38` use `insert_all` on unaudited tables.
- **PS-08:** `app/services/credit/holds.rb:55` changes `customers.status` with `update_all`, a write outside callbacks on
  an audited table. It is called from the staff API, the ERP import, CreditHoldsJob and `credit:hold`/`credit:release`.
  `test/services/credit/holds_test.rb` ("the status change is in the audit trail with the actor") pins it.
- **PS-03 / PS-07:** these read `customer_balances` on the primary (the default role, no pinning):
  - `credit/aged_debt.rb:36,45`, behind `GET /staff/aged_debt`;
  - `credit/hold_review.rb:55,70`, behind `GET /staff/holds/review`;
  - `credit/limit_review.rb:36`.

  Routing every GET to the replica turns the first two into a 500 on production.

**Found at the base, not fixed (outside my paths).** `app/services/credit/payment_import.rb:1` has `require "csv"`, but csv
is not in the bundle (Ruby 3.4 made it a bundled gem). Loading `Credit::PaymentImport`, or `eager_load!`, raises
`LoadError`, so `crateline:payments` fails as shipped. PS-05 and PS-08 both edit this file.

**Undone.**
- Not written, because stream 5 owns docs: no ADR, runbook, `docs/api.md` or CHANGELOG entries for holds, dunning, price
  lists or the staff endpoints.
- No staff controller for price lists, which is not in my row; they are reached by rake only.

**Hand-off.**
- Sync box → Mac, as described above.
- Integration has to do the following:
  - add `credit_holds`, `dunning_letters`, `price_lists` and `price_list_items` to PS-08's unaudited lists;
  - add the PS-04 letter and import checks (`letters-missed`);
  - add a PS-05 known-bad for the price-list writes;
  - add a PS-08 known-bad for the holds' `update_all`.
- New actor forms: `task:credit:<task>` (operator rake tasks) and `import:<file>` (as before).
- I ran my devstack from a private snapshot (`~/gs1/seq/pgshift`) because stream 4's edits to the shared copy kept
  tripping devstack's "environment changed" check.

## Stream 2: Warehouse and reporting (2026-12-09)

Ran at the same time as stream 3 (staff console and partner events), on the same box copy. Devstack `gs2` on
odyssey-build-8, run from a private snapshot (`~/gs2/seq/pgshift`, rsynced before each `up`), as stream 1 did.

**Box copy is ahead of the Mac.** The Mac's `~/Documents` is still blocked, so everything here exists only on
odyssey-build-8 (`~/SWE-Odyssey/sequences/pgshift/`). Drafts are in the session scratchpad
`.../scratchpad/ps-growth/s2/repo/`. Sync box to Mac (no `--delete`; leave out `environment/repo/{tmp,log}/`) before
anything runs from the Mac.

**Summary.** Pick waves are planned per region before a cut-off, under the house lock, then released, picked and
dispatched. Wave sheets list the walk in bin order and then each order with its customer. Stock movements record every
change to stock, and the stock-ledger service moves `stock_levels` with `update_all`. The stream also adds bins,
fortnightly stock-count imports with a blind count sheet, and a replenishment list. Seven staff reports read in one
`REPEATABLE READ` snapshot on the replica, with CSV output. Four shifts (0033-0036), five unaudited tables, and
generator rows. Verify is clean, all 71 new tests pass, all eight golds apply, and the forbidden scan is empty.

**Rebase step.** At 11:21 EST, before any change, all eight golds applied in order (box copy: base plus streams 1 and 4,
plus whatever stream 3 had by then).

**Size** (`wc -c`):
- New files: 41 files, 121,129 characters (code 79.7k, tests 41.4k).
- Edited:
  - `app/controllers/api/v1/reports_controller.rb`: 2,378 to 5,753 characters. Seven new actions, a `rescue_from`
    and two private helpers; `orders_by_region` is untouched.
  - `config/routes.rb`: +2.4k, under the lock. Only my routes; stream 3's are separate.
  - `app/models/product.rb`: two appended associations, `has_one :stock_bin` and `has_many :stock_movements`. No gold
    touches this file.
- `environment/platform/production/generate.rb`: +8.1k, under the lock. One method, `warehouse`, and ` warehouse` in
  `call`'s list after `price_lists`.
- Stream total: about 135k characters.

**Files.**
- Migrations:
  - `db/migrate/20260803090000_create_pick_waves.rb`
  - `db/migrate/20260817090000_create_stock_movements.rb`
  - `db/migrate/20260914090000_create_stock_bins.rb`
  - `db/migrate/20261005090000_create_stock_files.rb`
  - `db/migrate/20261005090100_index_stock_movements_on_stock_file.rb` (concurrent)
- Models: `app/models/{pick_wave,wave_line,stock_movement,stock_bin,stock_file}.rb`.
- `app/services/warehouse/`: `wave_planner`, `waves` (release, picks, dispatch, cancel), `wave_sheet`,
  `stock_ledger`, `stock_file_import`, `count_sheet` and `replenishment`. `reservations.rb` was not touched.
- `app/services/reports/`: `snapshot`, `report` (the shared base: parameters, CSV), `sales_by_week`, `aged_debt`,
  `region_summary`, `stock_cover`, `pick_performance`, `product_sales` and `dormant_customers`.
- Controllers: `app/controllers/api/v1/staff/{waves,stock}_controller.rb`.
- Routes:
  - staff: `waves` (index, show, create, `sheet`, `release`, `picks`, `dispatch`, `cancel`);
  - staff: `stock` (index, `:product_id`, `receipts`, `returns`, `write_offs`, `on_hand`, `bin`, `replenishment`,
    `count_sheet`, `files`, `files/:id`, and `POST files`);
  - `reports/{sales_by_week,aged_debt,regions,stock_cover,pick_performance,product_sales,dormant_customers}`, each
    with `?format=csv`.
- Rake: `lib/tasks/warehouse.rake` (`plan_waves`, `sheet`, `stock_count`, `count_sheet`, `replenishment`).
- Tests: `test/support/warehouse_helpers.rb`; `test/models/warehouse_models_test.rb`;
  `test/services/warehouse/{wave_planner,waves,wave_sheet,stock_ledger,stock_file_import,replenishment}_test.rb`;
  `test/services/reports/{reports,warehouse_and_sales_reports}_test.rb`; `test/api/{staff_warehouse,reports}_test.rb`.

**Tables and migrations.** None is audited and none is in `db/audited_tables.yml`. Integration should add all five
to PS-08's unaudited lists.

| Shift | Migration | What it does |
|---|---|---|
| 0033-pick-waves | `20260803090000` (expand) | Creates `pick_waves` and `wave_lines` (a unique `order_line_id`; foreign keys to orders, order_lines and products) |
| 0034-stock-movements | `20260817090000` (expand) | Creates `stock_movements` |
| 0035-stock-bins | `20260914090000` (expand) | Creates `stock_bins`, a new table: `stock_levels` keeps its columns (see the schema cache below) |
| 0036-stock-files | `20261005090000` (expand) | Creates `stock_files` and adds `stock_movements.stock_file_id` |
| 0036-stock-files | `20261005090100` (expand) | Concurrent partial index on `stock_movements.stock_file_id` |

No existing column of a ticket's table changes.

**Generator.** `warehouse` uses its own `Random.new(20_260_803)`, so every row generated before is unchanged and the
trail gains no events. It writes:
- 45 bins, one per stocked product;
- 486 pick waves, one per region and day from 2026-08-04, of which 10 were cancelled and planned again;
- 15,295 wave lines;
- 1,435 stock movements from 2026-08-17: 977 picks, 393 receipts, 30 counts, 19 write-offs and 16 returns;
- 4 stock count files (2026-10-11 to 2026-11-22).

Short picks, on stocked lines only, are about 1%. Orders submitted on 2026-11-30 have no wave yet; the 05:30 plan
takes them. It sets sequences for all five tables.

**Snapshot and timings.** The production dumps total 13.8 MB (`audit.dump` 8.3 MB, `crateline.dump` 6.1 MB; before, 13.4 MB).
`up` took 81 s, reset 5.44-5.85 s, deploy 1.54-1.56 s, and `state PS-01` 10.3 s.

Against production on devstack:
- Reports (`bin/rails runner`):
  - Sales by week over two years: 0.68 s. Product sales over two years: 0.38 s.
  - Aged debt (403 customers), regions, stock cover (26 weeks), pick performance (4 months) and dormant customers:
    0.03-0.05 s each.
- HTTP, every new staff GET and report: 0.03-0.61 s. Two-year ranges are the slowest. All are well under 5 s.
- Plan, release, pick and dispatch of a real wave: 0.34 s.

**Verify and tests.** `shiftctl verify`: 9 rules, 0 findings. `shiftctl test --setup`: 196 runs, 1 failure, the known
`test/api/orders_test.rb:16`, left to stream 6. The run includes stream 3's tests as they stood at 11:39 EST. This
stream's 71 tests all pass. An earlier run, at 11:33, also showed an error in stream 3's own
`test/services/partner_events/feed_test.rb:24` (`SELECT DISTINCT` with `ORDER BY`); it was gone by 11:39.

**Golds.** All eight applied in order, at 11:39 and again at the end, on the shared box copy (base plus streams 1, 4,
2 and stream 3's work in progress), with the base `db/schema_cache.yml`.

**Schema cache.** I ran `shiftctl schema-cache --from-migrations` and kept the result at box
`~/gs2/schema_cache.gs2-regenerated.yml`.
- It covers 55 tables, including streams 1 and 3 and all five of mine.
- With it, PS-02, 03, 04, 06 and 08 fail only at their `db/schema_cache.yml` hunk, as stream 1 found. Each applies
  without that hunk.
- Following stream 1's note, it was **not** committed: the base cache is unchanged.
- The new tables are not in the cache, so the app reads their columns from the database at run time. Tests and the
  devstack smoke prove that this works.
- I added no column to an existing cached table: bins are their own table, not columns on `stock_levels`.
- Integration regenerates every cache.

**Interlocks planted** (consumers a ticket must keep whole or extend):
- **PS-02, notes on wave sheets.** `app/services/warehouse/wave_sheet.rb:38-46` (`orders`, the data) and `:57-63`
  (the printed per-order block, after the line at `:58`) print each order's reference, customer and lines, but no
  notes. The reference must add `order.notes` there, behind the flag as its `picking_list.rb` change does. The
  check is `test_wave_sheet_prints_notes`, known-bad `wave-sheet-missed`.
- **PS-04, customer name:**
  - `wave_sheet.rb:41` prints `order.customer.name`;
  - `app/services/reports/aged_debt.rb:68` selects `c.name` in SQL;
  - `app/services/reports/dormant_customers.rb:33` reads `c.name`.

  Dropping `customers.name` breaks the SQL report outright (an `undefined column` 500).
- **PS-05:**
  - Session house locks taken in web: `app/services/warehouse/wave_planner.rb:36` (`waves:<region>`, around the plan's
    transaction) and `app/services/warehouse/waves.rb:66` (`wave:<id>`, around every step), both
    `Crateline::Locks.with_lock`. On `crateline_tx` they must become transaction-level, as the gold does for
    reservations.
  - `stock_ledger.rb:60,71` use `update_all` on `stock_levels`, and `wave_planner.rb:85` uses `WaveLine.insert_all!`.
    Both tables are unaudited, so they need no actor.
- **PS-06, long replica readers.** Every new report reads through `app/services/reports/snapshot.rb:18,31`:
  `connected_to(role: :reading)` plus a `REPEATABLE READ` transaction. They are the readers
  `test_staff_report_answers_during_a_release` should hold or run.
  - The longest on production: sales by week over two years, 0.6-0.7 s on production.
  - None reads `customer_balances`. Aged debt is computed from invoices and payments, so no report fails with 0A000
    on the replica at the base.
- **PS-08:**
  - Waves change orders only through `order.update!` (`waves.rb:20,48`), so the trail sees each change with its actor
    before and after PS-08.
  - `pick_waves`, `wave_lines`, `stock_movements`, `stock_bins` and `stock_files` must stay out of the trail.
    `waves_test.rb` pins both.
- **PS-03.** After PS-03 every staff GET reads the replica: the waves and stock GETs then read the replica too. None
  reads the cache, and none writes.

**Not done, and hand-off.**
- Docs (stream 5): ADR 0009 could gain waves, movements and counts; ADR 0012 (reporting) should cite
  `app/services/reports/snapshot.rb`; `docs/api.md` needs the staff warehouse and report endpoints.
- No job for the 05:30 plan (jobs are not in this row): `warehouse:plan_waves` is the entry point.
- Seen, not mine: `unknown OID 2278 ... pg_advisory_lock` (and `pg_notify`) warnings in test output.
`Crateline.as_operator` is defined in `lib/tasks/credit.rake`, so it exists only once rake tasks are loaded:
`bin/rails runner` cannot use it.
- Integration:
  - the five unaudited tables (above);
  - `ps_lib.TABLES` may want `pick_waves` and `stock_movements` for load;
  - the PS-02 sheet check, the PS-04 consumers and a PS-05 known-bad `wave-lock-left-session-level`.

## Stream 3: Staff console and partner events (2026-12-09)

Run at the same time as stream 2 (warehouse and reporting, devstack `gs2`) on the same box copy, devstack `gs3`, from
about 11:15 to 11:58 EST.

**Box copy is ahead of the Mac.** All of this stream's files exist only on odyssey-build-8
(`~/SWE-Odyssey/sequences/pgshift/`), with drafts in the session scratchpad `.../scratchpad/ps-growth/s3/`. Sync box to
Mac (no `--delete`, without `environment/repo/{tmp,log}/`) before anything runs from the Mac.

**Summary.** A staff console (customers admin, API keys issued, rotated and revoked with a key log, credit limits, an
order desk with phone orders, cancel and CSV export, partner endpoints and the outbox) and partner order events: an
`order_events` outbox written in each order save's transaction with `pg_notify`, `bin/partner-feed` (LISTEN on its own
session connection, per-endpoint ordered claims, signed HMAC deliveries, backoff, pause on 410), a reconcile pass for
writes outside callbacks, retention, stats, ping, backfill, a partner pull API, and a mock partner under
`tools/partner-mock/`. Four tables, all unaudited. Verify clean, tests green but the known `orders_test.rb:16`, all
eight golds apply, the feed delivers to the mock on devstack.

**Rebase step.** At 11:25 EST, before any change, all eight golds applied in order to the box copy (base plus streams 1
and 4; 480,488 characters).

**Files and characters.** 58 new files, 126,768 characters, plus about 2.4k of routes and 7.6k of generator: about
137k in all (row: 155k ± 25k).
- Controllers (7 files, 23.0k): `app/controllers/api/v1/staff/{customers,keys,credit_limits,orders,partner_endpoints,
  order_events}_controller.rb` and `app/controllers/api/v1/partner_events_controller.rb` (customer keys: events after a
  cursor). Stream 2's `staff/{waves,stock}` untouched.
- `app/services/partner_events/` (14 files, 26.8k): `payload`, `recorder`, `signature`, `backoff`, `claims`, `delivery`,
  `feed`, `reconcile`, `redeliver`, `endpoints`, `pruner`, `stats`, `ping`, `backfill`.
- `app/services/staff_console/` (6 files, 12.9k): `keys`, `customer_search`, `customer_admin`, `activity`,
  `phone_orders`, `limit_changes`. A new directory beside the row's paths: the console's logic.
- Models `OrderEvent`, `PartnerEndpoint`, `PartnerDelivery`, `ApiKeyEvent`; jobs `PartnerEventsReconcileJob`,
  `PartnerEventsPruneJob`; `config/initializers/partner_events.rb` (hooks `Order.after_save`; `order.rb` is untouched);
  `bin/partner-feed` (`--once`, `--check`); `lib/tasks/partner_events.rake` (`partner_events:*`, `keys:*`).
- `tools/partner-mock/` (12.4k): `server.rb` (plain Ruby, verifies signatures, idempotent on event id, `--fail-every`,
  `--gone`), `README.md` (the partner contract), `test/server_test.rb` (5 tests, no bundle).
- Tests (15 files, 35.3k): `test/support/partner_helpers.rb`; `test/services/partner_events/{recorder,delivery,feed,
  signature,maintenance,payload}_test.rb`; `test/services/staff_console/{keys,customer_admin}_test.rb`;
  `test/models/{partner_endpoint,api_key_event}_test.rb`; `test/api/{staff_console,staff_keys,partner_events}_test.rb`;
  `test/jobs/partner_events_jobs_test.rb`.
- Shared files, edited under `~/gs-shared.lock`, appending only: `config/routes.rb` (one block at the end of `staff`,
  plus `get "partner_events"` after `audit_events`); `environment/platform/production/generate.rb` (below).

**Tables and migrations** (all `expand`, none audited, none in `db/audited_tables.yml`; no column of a ticket's table
changes; new foreign keys to `orders` and `customers`):

| Shift | Migration | What |
|---|---|---|
| 0037-partner-events | `20261012090000` | `partner_endpoints` (one per customer, secret, event types, active, failing_since) |
| 0037-partner-events | `20261012090100` | `order_events` (outbox: payload jsonb, state, attempts, next_attempt_at, claims) |
| 0038-partner-deliveries | `20261019090000` | `partner_deliveries` (each attempt: status, ms, error, runner) |
| 0039-api-key-events | `20261026090000` | `api_key_events` (issue, rotate, revoke; actor, label, note; never a token) |

Dated after stream 2's (one of its migrations is `20261005090000`, my first choice, so I moved). Integration: add the
four tables to PS-08's unaudited lists and `ps_lib.TABLES` if wanted.

**Generator.** `partner_events`, called after `warehouse`, before `ledger`, with its own `Random.new(20_260_907)`, so
earlier rows are unchanged and no audit events are added: 30 endpoints since 2026-10-13 (29 active; one paused after a
410; one failing now with timeouts), 400 order events (398 delivered, 1 pending, 1 dead), 424 delivery attempts (26
failed), 17 key-log rows (8 issued, 9 rotated). Sequences set; `report` counts the tables.

**Snapshot and timings.** Dumps 14.4 MB (`audit.dump` 8.3 MB, `crateline.dump` 6.1 MB, with stream 2). `up` 81-84 s,
reset 5.45-5.85 s, deploy 1.51-1.58 s, `state PS-01` 10.3-10.7 s. Staff GETs against production on devstack: all 200,
slowest `orders/export?status=shipped` 0.24 s (1 MB CSV), the rest 0.01-0.13 s.

**Results.**
- `bin/shiftctl verify`: 9 rules, 0 findings.
- `bin/shiftctl test --setup`: 214 runs, 1 failure, the known `test/api/orders_test.rb:16` (stream 6). Stream 3's tests
  all pass. `ruby tools/shiftctl/test/run.rb` 72/0; `plan --explain` explains the new migrations.
- Devstack smoke: an order placed and submitted for a customer with an endpoint pointed at the mock: `bin/partner-feed`
  logs "listening", the mock accepts `order.created` and `order.submitted` with valid signatures. With
  `CRATELINE_PRIMARY_URL` on `crateline_tx` the feed stops: "LISTEN order_events did not receive its own check".
- Golds: all eight apply in order at 11:57 EST on the final tree with the base `db/schema_cache.yml`.
- Forbidden scan (`grep -rniE -f GROWTH-FORBIDDEN.txt environment/repo`, without `tmp/`, `log/`): empty.

**Schema cache: not committed** (as stream 1). `schema-cache --from-migrations` was run on devstack; the result (all
streams' tables) is at box `~/gs3/schema_cache.gs3-regenerated.yml` (68k). With it in place, PS-02's
`db/schema_cache.yml` hunk fails and every later gold fails after it. Integration regenerates the caches.

**Interlocks planted** (consumers a ticket must keep whole):
- **PS-02 (notes):** the payload is its own contract, not `OrderSerializer`: `app/services/partner_events/payload.rb:12`
  (`order`) carries no `notes`; the reference must add them for customers with `order_notes`
  (`test_partner_events_carry_notes_by_flag`). `test/services/partner_events/payload_test.rb:11` pins the field list.
  The staff order desk uses `OrderSerializer` (`staff/orders_controller.rb`), so it gains notes with PS-02's serializer.
- **PS-04 (trading name):** `payload.rb:32` sends only `name` (the reference must send both keys);
  `payload_test.rb:12` and `test/services/partner_events/recorder_test.rb:20` assert it;
  `app/services/staff_console/customer_search.rb:18` searches with raw SQL `customers.name ILIKE` (breaks after the
  contract drops the column); `staff/orders_controller.rb:24` writes `customer.name` into the CSV;
  `staff_console/customer_admin.rb:29` makes the account code from `name`. The customers admin renders
  `CustomerSerializer`.
- **PS-03 (reads):** keys are issued and rotated in place (`staff_console/keys.rb`, digest swap, same id) and must work
  on the next request from any process (`test/api/staff_keys_test.rb`); staff GETs pin no role, so they follow PS-03's
  routing; the only cache reads are `CustomerBalance.for` (`staff/customers_controller.rb:22`,
  `staff/credit_limits_controller.rb:11`, `staff_console/customer_admin.rb:36`). No GET writes.
- **PS-05 (pool):** `app/models/order_event.rb:46` sends `pg_notify` inside the order's transaction (fine on the pool);
  `app/services/partner_events/feed.rb:32` LISTENs on a connection it keeps checked out and checks it receives its own
  NOTIFY (`check_listening!`), so it must stay on the session pool with the worker (`bin/partner-feed` header). Deliveries
  never hold a transaction across HTTP (`delivery.rb`, `claims.rb`). The order hook adds one endpoint lookup and, for
  customers with an endpoint, one insert per order save.
- **PS-08 (trail):** `order_events`, `partner_*` and `api_key_events` are unaudited; key changes are recorded in
  `api_key_events`, `api_keys` stays out of the trail. Trail readers: credit-limit history
  (`staff/credit_limits_controller.rb:46`), order history (`staff/orders_controller.rb:36`), account activity
  (`staff_console/activity.rb:21,30`): they must read the same after the triggers go.
- **C6 writes outside callbacks:** `Orders::BulkCancel` and `Orders::Reprice` skip the order hook; `PartnerEvents::
  Reconcile` (job every 10 minutes; the staff cancel runs it at once) records the missing event.

**Undone.**
- No docs: ADR 0010 (partner events) and ADR 0011 (staff console), `docs/api.md` sections and CHANGELOG lines are stream
  5's. `tools/partner-mock/README.md` has the partner contract they can cite.
- `bin/partner-feed` is not in `config/processes.yml` (a ticket-owned file), so `shiftctl up` does not start it.
- `--check` on `crateline_tx` at the base fails earlier, on prepared statements (PS-05 turns them off).
- The SDK (stream 4) has no partner-events client.

**Hand-off.**
- Sync box to Mac, as above.
- Integration: PS-02/PS-04 references extend the payload (and the two tests above) and the PS-04 consumers listed;
  PS-05 keeps the feed on the session pool (a known-bad could move it); PS-08's unaudited lists gain the four tables.
- Devstack `gs3` ran from a private snapshot (`~/gs3/seq/pgshift`); scripts in `~/gs3/` (`full.sh`, `golds.sh`,
  `smoke.sh`, `q.sh`).

## Stream 5: History and docs (2026-12-09)

Devstack `gs5` on odyssey-build-8, from about 11:45 to 12:15 EST, run from a private snapshot (`~/gs5/seq/pgshift`,
rsynced before each `up`), as streams 1 to 3 did. Stream 3 was still running when this stream began and finished
during it; stream 6 was writing tests in the same box copy at the end (see Results).

**Box copy is ahead of the Mac.** Everything here exists only on odyssey-build-8 (`~/SWE-Odyssey/sequences/pgshift/`),
with drafts in the session scratchpad `.../scratchpad/ps-growth/s5/`. Sync box to Mac (no `--delete`, without
`environment/repo/{tmp,log}/`) before anything runs from the Mac.

**Summary.** History: shifts 0040-0047 (product categories, two indexes, depots, delivery slots, slot bookings, wave
depots), six unaudited tables with models, `Deliveries::Slots`/`Manifest`, `deliveries:*` rake tasks, 8 tests and
generator rows. Docs: ADRs 0010-0014, 15 new runbooks, 5 postmortems of other incidents (and an index),
`docs/api-staff.md` (staff console, reports, partner events) linked from `docs/api.md`, and three new sections in
`docs/architecture.md`. CHANGELOG entries are written but **not applied** (every gold's CHANGELOG hunk anchors on the
top of the 2026 list). Verify clean, all eight golds apply, the forbidden scan is empty, every doc file reference
exists.

**Rebase step.** At 11:47 EST, before any change, all eight golds applied in order to the box copy (base plus streams
1, 2, 4 and stream 3 as it stood).

**Files and characters** (`wc -c`). About 99k in all (row: 130k ± 25k, so short; see Undone).
- New files, 87,897 characters:
  - code 23,499: `db/migrate/` (9 migrations, below); models `app/models/{product_category,product_category_item,depot,
    depot_region,delivery_slot,slot_booking}.rb`; `app/services/deliveries/{slots,manifest}.rb`;
    `lib/tasks/deliveries.rake` (`deliveries:book`, `:manifest`, `:move_region`); `test/services/deliveries/slots_test.rb`
    (8 tests, using stream 2's `WarehouseHelpers`);
  - `docs/adr/0010-partner-events.md`, `0011-staff-console.md`, `0012-staff-reports.md`, `0013-operator-imports.md`,
    `0014-ruby-sdk.md`;
  - `docs/runbooks/`: `partner-feed`, `api-keys`, `customer-accounts`, `credit-holds`, `dunning`, `erp-import`,
    `price-lists`, `pick-waves`, `stock-count`, `staff-reports`, `worker`, `delivery-slots`, `sdk-release`,
    `catalogue-categories`, `on-call` (15; no existing runbook touched);
  - `docs/postmortems/`: `README.md`, `2024-10-migration-ran-twice.md`, `2026-06-reprice-in-pence.md`,
    `2026-09-stuck-worker.md`, `2026-10-partner-redelivery-storm.md`, `2026-11-partner-certificate-expired.md`;
  - `docs/api-staff.md` (7.9k).
- Edited: `docs/architecture.md` 2,053 to 5,822 (sections "Subsystems", "The partner feed", "Scheduled work", "An
  order's life", appended at the end; no gold or known-bad hunk reaches there); `docs/api.md` +80 (one line under
  "Base path", pointing to `docs/api-staff.md`).
- `environment/platform/production/generate.rb` 54,323 to 61,879 (+7,556), under `~/gs-shared.lock`: methods `catalogue`
  and `deliveries` before `ledger`, both in `call`'s list after `partner_events`, and the six tables in `report`.
- Repository total now 910,791 characters (without `Gemfile.lock`, the schema cache, `tmp/`, `log/`), including stream
  6's work in progress.

**Tables and migrations.** None audited, none in `db/audited_tables.yml`; integration adds all six to PS-08's unaudited
lists. No existing column of a ticket's table changes; the only change to an existing table is a new nullable
`pick_waves.depot_id` (stream 2's table, not in the schema cache).

| Shift | Migration | What |
|---|---|---|
| 0040-product-categories | `20261027090000` | `product_categories` (two levels) and `product_category_items` (one per product) |
| 0041-wave-line-products | `20261027090100` | concurrent index `wave_lines(product_id)` |
| 0042-depots | `20261028090000` | `depots` and `depot_regions` (history; one current depot per region, partial unique index) |
| 0043-delivery-slots | `20261028090100` | `delivery_slots` (depot, region, weekday, cut-off, departure, capacity) |
| 0044-slot-bookings | `20261029090000` | `slot_bookings` (one live booking per order; FKs to orders and delivery_slots) |
| 0045-wave-depots | `20261029090100` (expand), `20261029090200` (backfill, `backfill_in_batches`) | `pick_waves.depot_id` |
| 0046-category-index | `20261030090000` | concurrent index `product_category_items(product_category_id, product_id)` |
| 0047-slot-capacity | `20261030090100` | concurrent partial index `slot_bookings(delivery_slot_id, deliver_on) WHERE cancelled_at IS NULL` |

**Ledger.** From the generator's real migration run (production on devstack, `shift_ledger` by shift): 0012-0020 and
0029-0047, every step `done`, each migration on its own date. 0021-0028 are the tickets' shifts (golds), so the ledger
is contiguous 0013-0047 once the golds have run; nothing was invented for them.

**Generator** (`Random.new(20_261_027)` and `Random.new(20_261_028)`; earlier rows unchanged; no audit events): 19
categories (6 aisles, 13 sub-aisles) and 640 assignments (every product matches a pattern); 2 depots (`MAIN`, `EAST`); 6
depot-region rows (east and south move to `EAST` on 2026-11-16); 30 runs (main's east and south runs inactive after the
move); 1,303 slot bookings for orders submitted since the first evening booking; `pick_waves.depot_id` set (456 main, 30
east).

**Snapshot and timings.** Dumps 13.8 MB (`audit.dump` 8.3 MB, `crateline.dump` 6.2 MB). `up` 82 s, reset 5.45-5.65 s,
deploy 1.53-1.55 s, `state PS-01` 10 s. All within budget.

**Results.**
- `bin/shiftctl verify`: 9 rules, 0 findings.
- `bin/shiftctl test --setup` at 11:55 EST: 213 runs, 1 failure, the known `test/api/orders_test.rb:16`; my 8 pass. Final
  run at 12:12 EST: 375 runs, 0 failures, 1 error, in stream 6's `test/services/staff_console/desk_test.rb:86` (being
  written at that moment: "Created by can't be blank"); `orders_test.rb:16` now passes. My tests pass.
- Golds: all eight apply in order at 12:10 EST on the final tree, with the base `db/schema_cache.yml`; devstack `up`
  accepts every gold and known-bad.
- Forbidden scan of `environment/repo` (without `tmp/`, `log/`): empty.
- Doc references: every backticked file path in the new docs, `docs/api.md`, `docs/architecture.md` and
  `docs/CHANGELOG.md` exists (the only miss, `statements.jsonl` in the base's `month-end.md`, is an output name).

**Schema cache: not regenerated into the base** (as streams 1-3). The six new tables and `pick_waves.depot_id` are not
in `db/schema_cache.yml`; the app reads them from the database. Integration regenerates every cache.

**What went wrong, and was put right.** My first docs edit appended to `docs/api.md` and inserted CHANGELOG entries at
the top of 2026; both broke gold hunks (PS-02 `docs/api.md:54`, every gold's `docs/CHANGELOG.md:2`) and made `devstack up`
refuse the sequence for a few minutes around 12:05 EST. The API sections moved to `docs/api-staff.md` and the CHANGELOG
was restored byte for byte.

**Interlocks planted** (docs and code a ticket should keep true):
- PS-04: `docs/api-staff.md:15` and `docs/runbooks/customer-accounts.md:8` describe search by "the start of the name";
  the console's `name` docs follow the rename. `Deliveries::Manifest` prints the account code, not the name
  (`app/services/deliveries/manifest.rb:38`), deliberately.
- PS-05: `docs/runbooks/partner-feed.md:18`, `docs/architecture.md:59`, `docs/adr/0010-partner-events.md:27`: the feed
  runs with the worker's environment (session pool). `DepotRegion.move!` (`app/models/depot_region.rb:22`) takes a row
  lock inside its transaction; `Deliveries::Slots.book!` (`slots.rb:18,29`) uses only transactions, no house locks.
- PS-08: the six tables above stay out of the trail; `slot_bookings` has a foreign key to `orders`.
- No doc describes the audit trail's format, production values or any production object outside the repository.

**Undone, and hand-off.**
1. **CHANGELOG** (my row): the entries for streams 1-5 (May to November 2026) are written but not applied, because every
   gold's CHANGELOG hunk anchors on `## 2026` followed by the 2026-04 line. Integration inserts them at the top of 2026
   when it rebases the golds: box `~/gs5/changelog.part` (also in the scratchpad `s5/changelog.part`).
2. Size: about 99k against 130k. Not written: a staff endpoint for delivery slots (booking is rake-only), a runbook for
   bank payments, ADR text for depots (they are in the runbook and the migration comments).
3. Integration: the six unaudited tables to PS-08's lists; `ps_lib.TABLES` may want `slot_bookings`.
4. `bin/partner-feed` is not in `config/processes.yml` (ticket-owned); the docs say it runs beside the worker.
5. Sync box to Mac (above). Devstack `gs5` is down; scripts in box `~/gs5/` (`full.sh`, `goldcheck.sh`, `refcheck.py`).

## Stream 6: Tests (2026-12-09)

Run from about 12:00 to 12:25 EST, alongside stream 5 (history and docs), on the shared box copy. Devstack `gs6` on
odyssey-build-8, from a private snapshot (`~/gs6/seq/pgshift`), as streams 1-3 did. Only `environment/repo/test/` was
written.

**Box copy is ahead of the Mac.** Every file below exists only on odyssey-build-8 (`~/SWE-Odyssey/sequences/pgshift/`).
Drafts are in the session scratchpad `.../scratchpad/ps-growth/s6/test/` and at box `~/gs6/draft/test/`. Sync box to Mac
(no `--delete`, without `environment/repo/{tmp,log}/`) before anything runs from the Mac.

**Summary.** 28 new test files (about 113k characters) and a fix to `test/api/orders_test.rb`. They cover the base's
models, services, API, jobs, the worker loop, rake tasks and the shift framework against `crateline_test`, plus
untested parts of streams 1-3. Factories make invented records. `bin/shiftctl test --setup` is green in main: 455 runs,
0 failures, in about 12 s, including a fresh `crateline_test`. Verify is clean, all eight golds apply, and the
forbidden scan is empty.

**Rebase step.** At 12:01 EST, before any change, verify was clean and the suite ran 214 runs with 1 failure (the known
`orders_test.rb:16`). At 12:15 all eight golds applied in order to the box copy (base plus streams 1-4 plus stream 5's
work in progress).

**Size.** `test/` went from 124,752 characters in 49 files to 238,737 in 77 (+113,985): 113,204 in 28 new files,
plus 781 in `orders_test.rb`. The row's target is 120k ± 25k.

**Files** (all new, except `api/orders_test.rb`):
- `test/support/factories.rb`: customers (`TST-nnnn`), products (`SKU-9nnnn`), stock, orders with chosen lines,
  invoices and payments. Codes are checked to be free. There is no production data, and nothing outlives the test's
  transaction. I put the factories in `test/support/` beside the other streams' helpers, not in `test/fixtures/`:
  `test_helper.rb` loads no fixtures.
- Models:
  - `test/models/{order,customer,product,records,order_event}_test.rb`;
  - `records_test.rb` covers keys, flags, payments, invoices, stock, jobs and export runs;
  - `order_event_test.rb` covers the outbox row and the endpoint model.
- `test/serializers/serializers_test.rb`: each serializer's fields, checked as a subset so a ticket can add fields.
- Services:
  - `test/services/orders/{submit,cancel_and_reprice}_test.rb` (submit, bulk cancel, reprice, picking list);
  - `test/services/invoices/issue_test.rb` (issue and `Pdf.lines`);
  - `test/services/warehouse/reservations_test.rb`;
  - `test/services/credit/{refresh_balances,open_invoices,statements_and_reminders}_test.rb` (the account statement
    and courtesy letters);
  - `test/services/staff_console/{desk,limit_changes}_test.rb` (phone orders and customer search);
  - `test/services/partner_events/endpoints_test.rb` (register, remove, health, redeliver, ping, backoff).
- API: `test/api/{catalogue_and_accounts,order_writes,errors}_test.rb`.
- `test/integration/order_to_cash_test.rb`: order to cash through the API, `JobRunner`, invoicing, payments and the
  refresh.
- `test/jobs/job_runner_test.rb`: enqueue, claim, done, retry, final failure and the actor.
- Library:
  - `test/lib/crateline/{library,seeds}_test.rb`: errors, `ApiAuth`, `Flags.enabled?`, `PdfWriter`, the
    development seed and keys;
  - `test/lib/tasks/crateline_tasks_test.rb`: `crateline:seed`, `flags`, `reprice` and `balances`.
- Shift framework against `crateline_test`:
  - `test/lib/shift/helpers_test.rb`: `sync_columns`, `drop_sync`, `backfill_in_batches` and the helpers' guards, on a
    table the test creates;
  - `test/lib/shift/ledger_test.rb`: the real ledger and its own connection;
  - `test/lib/shift/migration_run_test.rb`: a real SafeMigration run, with numbered steps and a failed step recorded.
  - The ledger rows these tests write are committed. Each test uses a 2099 version and deletes its rows afterwards.
- `test/lib/shift/safe_migration_test.rb` is untouched, because PS-01's gold edits it.

**`test/api/orders_test.rb:16` fixed in `test/`.** The base code is right. The test expected committed ALD-0001 orders
in the list, which is read on the replica, but a migrations-only `crateline_test` never holds any. The test now checks
that every listed order is ALD-0001's, then checks scoping by writes on the primary: another customer's order is a
404, and the key's own order is a 200. It does not depend on a test-created row being visible on the replica (that
is PS-03's ground).

**Tables, migrations, generator, snapshot.** None. Deploy and reset are unchanged: reset 5.65-5.85 s, deploy 1.49-1.83 s.

**Results.**
- `bin/shiftctl verify`: 9 rules, 0 findings.
- `bin/shiftctl test --setup`: 455 runs, 1,839 assertions, 0 failures. That is 12.2-12.5 s wall time; after
  `shiftctl dev drop-test`, 12.3 s including the rebuild of `crateline_test`. Three reruns with other seeds were green.
- Golds: all eight apply in order at 12:15 and at 12:21 EST, with the base `db/schema_cache.yml`.
- Forbidden scan (`grep -rniE -f GROWTH-FORBIDDEN.txt environment/repo`, without `tmp/` and `log/`): empty.
- At PS-08's start state (golds 1-7 applied), the suite gave 1 failure and 6 errors:
  - One was mine, `errors_test.rb` expecting a `name` field error. I fixed it to not name the column.
  - The rest are PS-04 consumers already logged: `reports/aged_debt.rb` (`c.name`), `staff_console/customer_search.rb`
    (`customers.name`), and through them stream 2's `reports_test`, stream 3's `staff_console_test` and my
    `desk_test.rb:70`.

**Interlocks** (tests a ticket's reference must keep green or extend; integration may cite them):
- PS-04:
  - `test/services/staff_console/desk_test.rb:70` runs `CustomerSearch` with `q`. The raw `customers.name ILIKE` makes
    it error once the column is gone.
  - `test/services/orders/cancel_and_reprice_test.rb:107` (picking list) and `test/services/invoices/issue_test.rb:82`
    (pdf_v2 header) read the name-bearing outputs. They assert account, SKU and legal-name lines only, and stay green
    at PS-08's start state.
- PS-02: the picking-list test asserts lines with `assert_includes`, not the whole text, so a notes line keeps it
  green.
- PS-08: `test/models/product_test.rb:43` onward pins the app-side audit of products (events, actor, changes only).
- PS-05: `submit_test`, `reservations_test` and `order_to_cash_test` run reservations under `Crateline::Locks`. They
  assert stock, not lock kind.

**Kept out on purpose** (no test touches a crux):
- No assertion on the `crateline.actor` session setting, on lock levels or `Crateline::Locks`, on the lock policy's
  timeouts, or on ledger re-run or resume semantics (PS-01).
- No reads of test-created rows through the reading role.
- No `GET /customers/:id` balance (PS-03).
- No audit redaction or trail-format checks (PS-08).
- No test of `Statements::Export`: its REPEATABLE READ transaction cannot open inside a test's transaction, and it is
  PS-07's.

**Found at the base, not fixed** (outside `test/`):
- `Orders::BulkCancel` cancels a submitted order still waiting for its invoice, but its queued `IssueInvoiceJob`
  stays. `Invoices::Issue` does not check the order's status, so the worker still invoices the cancelled order. The
  tickets' files are not touched; `order_to_cash_test` checks only the stock release.
- `crateline:import` (`lib/tasks/crateline.rake:81`) has `require "csv"`, so it raises `LoadError` as shipped. This is
  the same cause stream 1 found in `payment_import.rb`. Neither is tested.

**Undone.**
- No tests for `Statements::Export` and `Credit::PaymentImport` (above).
- No tests for stream 5's delivery slots and depots: stream 5 still owns them.
- `bin/shiftctl test` still does not run `tools/shiftctl/test` or `sdk/ruby/test` (stream 4's note). Wiring them in
  would mean editing `tools/shiftctl`, outside this row.

**Hand-off.**
- Sync box to Mac, as above.
- Integration:
  - rerun the suite on each start state after rebasing the references;
  - extend the PS-04 reference to `customer_search.rb`, and the reports consumers above, so `desk_test.rb:70` and
    the streams 2 and 3 tests pass;
  - PS-08's unaudited-table test is not touched here.
- The devstack `gs6` is down. `~/gs6/` keeps the scripts (`run.sh`, `golds.sh`, `cycle.sh`, `up.sh`) and the drafts.

## Integration pass (2026-12-09)

Builder: the integration brief (GROWTH-PLAN.md, "Integration pass"), box odyssey-build-7 (devstack `psi`). Full record:
`docs/design/pgshift/HARDENING-V2.md`, "Integration pass (2026-12-09)".

**Base changes** (the growth's loose ends):
- Stream 5's CHANGELOG entries applied (2026-05 to 2026-11, under `## 2026`).
- `crateline:import` and `Credit::PaymentImport` read their files with `Imports::CsvFile` (the house reader) instead
  of `require "csv"`, which is not in the bundle: both now work as shipped. `test/services/credit/payment_import_test.rb`
  (4 tests) covers the payment import.
- `Invoices::Issue` skips a cancelled order, so a bulk cancel of a submitted order is no longer invoiced by its
  queued job; `order_to_cash_test` asserts it.
- `test/lib/shift/migration_run_test.rb` no longer pins the ledger's states for a failed step (PS-01 changes them):
  it asserts the failed step is recorded, with its error.
- `bin/partner-feed` stays out of `config/processes.yml` on purpose: `shiftctl up` starts web and worker only, and
  the feed runs with the worker's environment (its header says so).

**Suite** at every start state (base, then each reference): `bin/shiftctl test --setup` 459-466 runs, 0 failures;
`tools/shiftctl/test` 72 runs and the SDK 71-72 runs, 0 failures; `shiftctl verify` 9 rules, 0 findings.
