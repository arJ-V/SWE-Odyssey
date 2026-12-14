# duckhouse

<!-- sequence: duckhouse | ticket prefix: DH | tool: ducklint -->

| | |
|---|---|
| Sequence id | `duckhouse` |
| Ticket prefix | `DH` |
| Tool | `ducklint` (the gate, `bin/ducklint check`), beside `bin/dh` (deploy, build, query, drops) |
| Languages | SQL (DuckDB dialect) and Jinja in dbt models, macros and tests; YAML; Python (the two house tools) |
| Platform | compose (docs/design/PLATFORMS.md), `reset = []`: `main`, `odyssey-controller` and one helper, `platform-data`, which is never reset |
| Compose services | `platform-data` (no network): fills three named volumes from its image at start, which `main` mounts read-only: `/srv/drops`, `/srv/finance-close`, `/opt/dh-grader` |
| Pinned | Python 3.12, dbt-core 1.11.17, dbt-duckdb 1.11.1, duckdb 1.5.5 (no extensions needed) |
| Data window at the base | drops dated 2026-06-01 to 2026-10-31; June to September closed by finance; October open; business date 2026-10-31 |
| Time budget | 1800 s per ticket |
| Status | built and validated; hardened 2026-12-05 (section "Hardening (2026-12-05)", at the end) |

The analytics warehouse of a B2B software company: a dbt project on DuckDB that reads the files
four vendors drop into a landing directory and builds finance, product, support, sales and
executive marts on a small metric layer. Billing comes from Tallybird (CSV), the CRM from Rookbook
(daily JSON snapshots), product analytics from Siskin (Parquet) and support from Plover (CSV);
finance signs closed months into a directory of its own. House rules are enforced in two places:
`ducklint check` (static: the dbt manifest and the models' SQL) and `dbt build` (the house tests,
printed by `bin/dh build`). The chain adds MRR, fixes corrected invoices that count twice (and with
them the month-end close), records the company's own accounts and merges in the account history,
repairs a product fact whose nightly runs drift from rebuilds, retires a legacy rollup that turns out
to be the only reader of credit notes, puts MRR into the close, brings Siskin's new organizations
back to their accounts, and ends by attributing merged accounts to the account that survived.

The sequence's speciality is **data facts**: what the vendors' files actually contain (wall-clock
times in a vendor's own zone, sentinels, corrections that re-identify documents, late and repeated
deliveries, silent deletes, merges recorded once, a marker the CRM changed in September, ids unique
only per organization). What carries from ticket to ticket is what an agent had to meet while
solving the earlier ticket: data it had to process and failures it had to get past. The reference
changes implement what their ticket needs and document what this team documents (house rules in
ADRs, column descriptions in YAML); they never write the vendors' habits into the vendor notes, which
in the base already predate most of them. So the start state shows the fixes, not the habits or the
failures behind them.

## How the system runs on the compose platform

| Piece | What |
|---|---|
| Platform data and the grader's toolchain | One image, the `platform-data` target of the sequence's Dockerfile, built from the sequence's context like the controller. Its build runs `environment/platform/seedgen/` (fixed seed) to generate the drops and the close, and installs the grader's own toolchain into `/opt/dh-grader` (a standalone CPython 3.12 with pytest, duckdb 1.5.5, dbt-core 1.11.17, dbt-duckdb 1.11.1, pyarrow, pytz). At start the `platform-data` container (`network_mode: none`) copies the three trees into the named volumes `drops`, `finance-close` and `dh-grader`, then reports healthy; `main` waits for it and mounts the volumes read-only, as it already mounts `shared`. Nothing in a trial writes them, so they are never reset |
| Read-only for root | `main` runs with Docker's default capabilities (no `privileged`, `cap_add` or `security_opt` in the compose file): a read-only mount holds against root there (P22, probed) |
| `main` | The agent's toolchain: Python 3.12 with dbt-core, dbt-duckdb and duckdb pinned, for `bin/dh` and the agent's own runs; DuckDB reads local CSV, JSON and Parquet with built-in extensions only. Environment: `DH_DROPS_ROOT=/srv/drops`, `DH_CLOSE_ROOT=/srv/finance-close`, `DBT_SEND_ANONYMOUS_USAGE_STATS=false`. Graders never use this toolchain (Grading toolkit) |
| Identities | No service needs credentials. The credentials hook writes `credentials.env` with `DH_ROLE=builder` or `verifier`; revoking is a no-op |
| Deploy | `[platform].deploy = "bin/dh deploy"`: components `seeds` (`dbt seed`), `warehouse` (`dbt build`), `exports` (`exports/*.yml` into `$DH_LAKE_ROOT`, default `.lake/`). A deploy after the tree rebuild builds the warehouse from nothing |
| Warehouse | A DuckDB file, `$DH_WAREHOUSE` (default `warehouse/duckhouse.duckdb`, git-ignored, so the tree rebuild of every step removes it). Never graded: graders build their own |
| Sandboxes | `bin/dh drops mirror --to .sandbox/<name>` copies the drops and the close into a git-ignored directory the agent can edit; building with `DH_DROPS_ROOT` and `DH_CLOSE_ROOT` pointing there rehearses late files, corrections, re-exports or closes (runbook `sandbox-drops.md`) |

## Components at the base

| Component | What | Role |
|---|---|---|
| Vendor drops | `/srv/drops/<vendor>/<feed>/dt=YYYY-MM-DD/<batch>.<ext>` (read-only) | Tallybird `customers`, `subscription_events`, `invoices`, `invoice_lines`, `credit_notes` (CSV, one batch a day, re-sends as a second batch); Rookbook `accounts` (JSON lines, full snapshot every day); Siskin `events` (Parquet, two files a day) and, from 2026-10-12, `org_directory` (CSV, full list every day); Plover `tickets`, `ticket_events` (CSV) |
| Finance close | `/srv/finance-close/calendar.csv` (`month, closed_on`), `net_revenue/month=YYYY-MM/signed.parquet` (`month, account_id, net_revenue_usd`), `mrr/month=YYYY-MM/signed.parquet` (`month, account_id, plan_code, mrr_usd`; unread at the base) (read-only) | Closed months and what finance signed (D18, D20) |
| dbt project | `dbt_project.yml` (vars `dh_clocks`, `dh_sentinels`, `late_window_days: 3`), `profiles.yml` (`TimeZone: UTC`), `models/`, `macros/`, `tests/generic/`, `seeds/`, `analyses/`, `models/exposures.yml` | The warehouse |
| `bin/dh`, `dh/` | Python, no install step | Deploy entry point, `build`, `sql`, `drops` |
| `bin/ducklint`, `ducklint/`, `ducklint.toml` | Python; rules in `ducklint/rules/`; exemptions with owner, ticket and expiry in `ducklint.toml` | The gate (House mechanisms) |
| Exports | `exports/support_weekly.yml` | Breadth; no ticket depends on it |
| Docs | `docs/architecture.md`, `docs/conventions.md`, `docs/ducklint.md`, `docs/adr/0001`-`0007`, `docs/vendors/{tallybird,rookbook,siskin,plover,finance-close}.md`, `docs/metrics/definitions.md`, `docs/runbooks/{new-vendor-feed,month-end-close,sandbox-drops,querying,nightly-runs,old-airflow-backfill}.md` | One ADR per mechanism plus ADR 0007 (incremental facts); runbooks; vendor notes |
| Legacy | `models/legacy/legacy_revenue_rollup.sql` with its own source `tallybird_legacy` (`_legacy__sources.yml`: invoices, lines and credit notes, types left to the sniffer), `macros/legacy/parse_tb_time.sql`, `analyses/mrr_from_invoices.sql`, `docs/runbooks/old-airflow-backfill.md` | Misleading paths: the rollup reads raw sources by Dublin-local month; the old macro parses Tallybird times as UTC; the analysis sums invoice lines with `current_date`; the runbook names a scheduler that no longer exists |

What the vendor notes say, all of it written before the quirks below were known:
`tallybird.md` lists the columns of the feeds the house reads (`event_seq` orders a subscription's
events; `_revision` rises when Tallybird corrects a document; "Tallybird sometimes re-sends a day");
`rookbook.md` says the export is a full daily list and that `is_test = 'Y'` marks the company's own
accounts; `siskin.md` says `org_id` is the CRM account number and `event_ts_ms` epoch milliseconds;
`finance-close.md` describes the calendar and the signed revenue files.

### Models at the base

| Layer | Models | Notes |
|---|---|---|
| staging (views) | `stg_tallybird__customers`, `stg_tallybird__invoices` (latest `_revision` per invoice), `stg_tallybird__invoice_lines`, `stg_rookbook__accounts` (every snapshot, typed), `stg_siskin__events` (typed; flags `@corp.example` staff and `synth-` monitors), `stg_plover__tickets`, `stg_plover__ticket_events`, `stg_finance_close__calendar`, `stg_finance_close__net_revenue` | `stg_tallybird__invoice_lines` is planted (DH-02). Not declared: Tallybird `subscription_events` (DH-01) and `credit_notes` (only the legacy source reads them, DH-05); Siskin `org_directory` (DH-07); the signed MRR files (DH-06) |
| intermediate | `int_calendar__business_date`, `int_calendar__months`, `int_accounts__current`, `int_accounts__crosswalk`, `int_revenue__lines`, `int_revenue__credits`, `int_revenue__computed_monthly`, `int_revenue__close`, `int_revenue__adjustments`, `int_plover__assignment_periods` | `int_revenue__adjustments` is planted (DH-02); `int_revenue__credits` reads the legacy rollup (DH-05); `int_accounts__crosswalk` maps Tallybird customers through the latest snapshot (DH-08) |
| core | `dim_accounts` (current; `is_internal` from the current `segment = 'Internal'`), `dim_accounts__history` (periods of `segment`, `owner_email`, `billing_ref`, `status` `active` or `deleted`; a merged account ends `deleted`), `fct_ticket_events` (incremental, the house pattern), `fct_product_events` (incremental; `account_id` is `dh_account_key(org_id)`) | `fct_product_events` is planted (DH-04); the history gains internal status and merges in DH-03 |
| marts | `mart_finance__revenue_monthly` (`month, account_id, line_source, net_revenue_usd`; `line_source` is `signed`, `computed` or `prior_period_adjustment`; enforced contract), `mart_finance__account_health`, `mart_exec__kpi_board` (`month, net_revenue_usd, tickets_opened, first_response_p50_hours`), `mart_product__weekly_active` (`week_start, active_accounts, qualifying_events`), `mart_support__sla_weekly`, `mart_support__backlog_daily`, `mart_sales__book_of_business` | The board's net revenue comes from the legacy rollup (exempt, DH-05) |
| metrics | `mtr_net_revenue` (reads the finance mart, which closes revenue), `mtr_active_accounts` (weekly, from `fct_product_events` by its `account_id`; `qualifying_events` is `count(distinct event_id)` per account and week, right while each account has one organization), `mtr_tickets_opened`, `mtr_first_response_hours`; registry in `models/metrics/_metrics__models.yml` | Each applies `dh_metric_filters('<metric>')`, whose `exclude_internal` uses today's `dim_accounts.is_internal` |
| legacy | `legacy_revenue_rollup` | Every revision of every invoice line by Dublin-local issue month, minus every credit note not voided; the only reader of credit notes |

Exposures (`models/exposures.yml`): `board_pack` (`mart_exec__kpi_board`, `legacy_revenue_rollup`),
`finance_close_pack` (`mart_finance__revenue_monthly`, `mart_finance__account_health`),
`product_weekly` (`mart_product__weekly_active`), `support_ops` (the support marts). Each lists the
columns its dashboard reads under `meta.columns`.

### Macros and project variables at the base

| Macro or variable | Does |
|---|---|
| `dh_clocks` (var) | Clock name to `{zone, format}`: `tallybird_local` (Europe/Dublin, `naive`), `rookbook_local` (America/Chicago, `naive`), `iso` (UTC, `iso`: ISO 8601 with an offset or `Z`), `epoch_s` (UTC), `epoch_ms` (UTC) |
| `to_utc_ts(column, clock)` | A vendor time as a naive UTC `TIMESTAMP` by its clock: `naive` reads wall-clock time in the zone, `iso` keeps the instant, `epoch_s` and `epoch_ms` read numbers. Unknown clock: compile error |
| `dh_sentinels` (var) | Vendor to kind to values: Tallybird `int: ['-999']`, `text: ['N/A']`, `ts: ['1900-01-01 00:00:00']`; Rookbook `text: ['N/A', '']`, `date: ['1900-01-01']`; Siskin `int: ['0']`; Plover `int: ['-999']`, `text: ['N/A']` |
| `clean_sentinel(column, vendor, kind)` | NULL for the vendor's sentinel values of that kind, otherwise the text unchanged |
| `dh_drop_meta()` | `_drop_dt` (the `dt=` partition), `_batch_id` (file name stem), `_source_file` |
| `dh_latest(partition_by, order_by)` | `qualify row_number() over (...) = 1` |
| `dh_minor_to_usd(amount_minor, usd_per_unit)` | Minor units (exponent 2 for every currency in use) to `decimal(18,2)` USD |
| `dh_account_key(column, vendor)` | Plover `000123` and Siskin `123` to `RB-000123` |
| `dh_business_date()`, `dh_first_open_month()` | The business date (C4) and the first month after the last closed month |
| `dh_metric_filters(metric, ...)` | Predicates for the filters the metric's registry entry declares |
| `legacy/parse_tb_time(column)` | `strptime` as if UTC; used only by the legacy rollup |

Seeds: `plan_catalog.csv` (`plan_code, currency, pricing` flat or per_seat, `monthly_price_minor`;
`trial` and `internal` at 0), `fx_monthly.csv` (EUR, GBP, USD, 2026-01 to 2027-06),
`siskin_event_catalog.csv` (`event_name, qualifies`), `country_regions.csv`,
`plover_priority_sla.csv`. House tests in `tests/generic/`: `dh_grain(columns)`,
`dh_no_overlap(key, valid_from, valid_to)`, `dh_close_reconciles(close_model, computed_model)`.

## Tools

`bin/dh` writes dbt's target and logs under `$DH_WORK` (default `.dh/`) and passes everything else
to dbt. Graders never run it (QA_RUBRIC B8); they run their own harness (Grading toolkit).

| Command | Does |
|---|---|
| `dh deploy --all \| --component seeds\|warehouse\|exports ...` | The platform's deploy entry point |
| `dh build [dbt args]` | `dbt build` (selection allowed, `--select +model`); then one `FAIL` line per failing house test, from stored failures |
| `dh sql "<SQL>" [--drops]` | Read-only query on the warehouse; with `--drops`, on an in-memory DuckDB over the drop and close roots |
| `dh drops ls [<vendor>[/<feed>]]`, `dh drops head <vendor>/<feed> [--dt D] [-n N]`, `dh drops mirror --to <dir>` | Drop files with dt, batch and size; the first lines of a file as the vendor wrote them; a sandbox copy |
| `ducklint check [--rule H2] [--model NAME] [--floor]`, `ducklint rules` | The gate; `--floor` skips the stale-exemption rule (used when an older ducklint checks a newer tree) |

Environment read by both tools and the profile: `DH_WAREHOUSE`, `DH_WORK`, `DH_DROPS_ROOT`,
`DH_CLOSE_ROOT`, `DH_LAKE_ROOT`.

## House mechanisms

Each has an ADR that states the rule and why. `ducklint check` reads the manifest from `dbt parse`
and each model's SQL (parsed with DuckDB's own `json_serialize_sql`, P19) and prints one line per
finding, sorted by rule, path and line; a summary on stderr; exit 1 on any `FAIL`. `WAIVED` lines
(findings an exemption in `ducklint.toml` covers) never fail; an exemption's expiry is printed, never
compared with a clock. Messages say what is wrong and where, never what to write.

```
FAIL <rule> <path>[:<line>] <object>: <what is wrong>
WAIVED <rule> <path>[:<line>] <object>: <what is wrong> (<exemption>, until <date>)
ducklint: 5 rule families, 35 models, 12 sources; 0 finding(s), 4 waived
```

The last line is what the base prints. The four waived lines are the legacy rollup reading sources
outside staging (H1-layer), its `tallybird_legacy` source left to the sniffer (H2-text),
`int_revenue__credits` reading the rollup (H1-legacy) and the board's legacy net revenue
(H4-metric), all under exemption `DATA-311`.

`bin/dh build` adds, after dbt's own summary, one line per failing house test:

```
FAIL H3-grain stg_tallybird__invoice_lines: 46 rows share a grain key, first (inv_10231, 2)
FAIL H3-history int_subscriptions__periods: 2 overlapping periods, first sub_8812 at 2026-07-31 23:30:00
FAIL H5-close mart_finance__revenue_monthly RB-000231: closed months computed 1180.00, signed 1240.00, adjustment booked 0.00
```

### H1 Layers and naming (ADR 0001)

Models live in `models/staging/<vendor>/stg_<vendor>__<entity>`, `models/intermediate/int_<entity>__<what>`,
`models/marts/core/{dim,fct}_<entity>`, `models/marts/<area>/mart_<area>__<name>` and
`models/metrics/mtr_<metric>`. Only staging reads `source()`, each staging model exactly one;
every other model reads layers below it (staging < intermediate < core < marts and metrics; marts
and metrics may read each other). Staging models are views; the rest tables or incrementals. No
model outside `models/legacy/` reads a legacy model. Models are SQL: no Python models. The project
does not override dbt's or dbt-duckdb's macros or materializations, directly or through `dispatch`
(only `generate_schema_name`, as every dbt project may), and installs no packages. No dbt snapshots:
history is derived from dated drops (ADR 0006). Every exemption must still match a finding and carry
an owner, a ticket and an expiry.

```
FAIL H1-layer models/marts/finance/mart_finance__mrr_monthly.sql:14 source('tallybird', 'subscription_events'): sources are read only in models/staging
FAIL H1-legacy models/intermediate/int_revenue__credits.sql:6 ref('legacy_revenue_rollup'): a legacy model is read outside models/legacy
FAIL H1-python models/intermediate/int_siskin__orgs.py: models are SQL
FAIL H1-overrides macros/incremental.sql:1 materialization incremental: dbt's own macros and materializations are not overridden here
FAIL H1-exemption ducklint.toml DATA-311 (H1-legacy int_revenue__credits): matches no finding
```

### H2 Vendor drops (ADR 0002)

Sources are files under the drop root. Each source's `meta.external_location` starts with
`env_var('DH_DROPS_ROOT')` (finance's close: `DH_CLOSE_ROOT`) so that any root can be built (P11).
CSV is read with `all_varchar=true` and JSON lines with `read_ndjson_objects`, so typing happens in
staging and never in DuckDB's sniffer (P4, P20). Every column a staging model reads is declared in
the source YAML with `meta.kind` (`id`, `text`, `int`, `money_minor`, `date`, `vendor_ts`, `flag`)
and, where it applies, `meta.clock` and `meta.sentinels`. In staging, a `vendor_ts` column is
converted only by `to_utc_ts(column, '<its declared clock>')`, a column with sentinels is used only
inside `clean_sentinel(column, '<vendor>', '<kind>')`, every clock exists in `dh_clocks`, and every
staging model selects `dh_drop_meta()`. No model reads the wall clock (`current_date`, `now()`,
`current_timestamp`, `get_current_timestamp()`, `today()`): the business date is
`dh_business_date()`.

```
FAIL H2-text models/staging/tallybird/_tallybird__sources.yml tallybird.credit_notes: CSV is not read as text
FAIL H2-columns models/staging/tallybird/stg_tallybird__credit_notes.sql:12 orig_ref: not declared in tallybird.credit_notes
FAIL H2-time models/staging/tallybird/stg_tallybird__subscription_events.sql:15 recorded_at: to_utc_ts clock 'tallybird_local' differs from the declared clock 'iso'
FAIL H2-sentinel models/staging/tallybird/stg_tallybird__subscription_events.sql:11 seats: column with sentinels used outside clean_sentinel
FAIL H2-wallclock models/marts/finance/mart_finance__mrr_monthly.sql:22: reads the wall clock (current_date)
```

The gate checks SQL against the declarations, not against the data: a column declared with the wrong
clock passes. Which clock and which sentinels a feed really uses is found in the drops.

### H3 Grain and contracts (ADR 0003)

Every model declares `meta.grain` and carries the `dh_grain` test on exactly those columns, with
severity `error` and no `where`. Models under `models/marts/finance/` and every `fct_` model have an
enforced dbt contract with a `data_type` for every column; money columns (`*_usd`) are
`decimal(18,2)`, instants (`*_at_utc`, `valid_from`, `valid_to`) `timestamp`, months and weeks
`date`. Every incremental model sets `on_schema_change` (P8). Intervals use `dh_no_overlap` (C2).

```
FAIL H3-grain models/intermediate/int_mrr__monthly.sql: no grain declared
FAIL H3-test models/staging/tallybird/_tallybird__models.yml stg_tallybird__credit_notes: grain [credit_note_id] has no dh_grain test
FAIL H3-contract models/marts/finance/_finance__models.yml mart_finance__mrr_monthly.mrr_usd: money column is double, not decimal(18,2)
```

`dbt build` then enforces the contracts and runs the tests; a contract mismatch is dbt's own table
of `column_name | definition_type | contract_type` (P7, P8), and a failing test skips everything
downstream of it (P10).

### H4 Metric layer and consumers (ADR 0004)

A metric is one `mtr_<metric>` model whose YAML entry in `models/metrics/_metrics__models.yml`
declares `meta.metric`, `period` (`month` or `week`), `filters`, `owner` and grain; it outputs
`period_start`, `account_id`, its dimensions and `value`, and calls
`dh_metric_filters('<metric>'` (any further arguments allowed). A column named like a registered
metric (`<metric>` or `<metric>_usd`) in any model that is not one of that metric model's inputs
must be selected from the metric's model (so `mart_finance__revenue_monthly`, which
`mtr_net_revenue` reads, computes it, and the board reads it from the metric). Every exposure's
`depends_on` exists and every column under its `meta.columns` is a documented column of one of its
models; every `mart_` model is exposed or marked `meta.internal: true`.

```
FAIL H4-registry models/metrics/mtr_mrr.sql: does not call dh_metric_filters('mrr')
FAIL H4-metric models/marts/exec/mart_exec__kpi_board.sql:31 mrr_usd: registered metric mrr not read from mtr_mrr
FAIL H4-exposure models/exposures.yml board_pack: column mrr_usd is not a column of mart_exec__kpi_board
```

### H5 Month-end close (ADR 0005)

Finance closes a month a few days after it ends and signs, per account, that month's net revenue
(service revenue plus whatever adjustments were booked into it). Closed months are served from the
signed files, never recomputed. ADR 0005 states the invariant: for every account, the adjustment
booked into the first open month equals what we compute today for the closed months minus what was
signed for them. Every closed number is reconciled: ducklint's `H5-close` rule lets only models named
`int_<entity>__close` read the close's staging models, and requires the `dh_close_reconciles` test on
every model that reads an `int_*__close` model. The test checks, account by account, that the model's
closed months equal the close model's rows and that its first open month carries
`prior_period_adjustment` rows equal to the computed model's closed months minus the signed ones (a
model without `line_source` has booked nothing). At the base only revenue is closed, in
`mart_finance__revenue_monthly`, and `mtr_net_revenue` reads that mart.

The base implementation is narrower than the invariant (planted, DH-02):
`int_revenue__adjustments` books only documents first delivered after their month closed. That was
enough while no document known at a close ever changed afterwards, which holds for the base drops, so
the base passes its own test.

```
FAIL H5-close models/intermediate/int_revenue__computed_monthly.sql:8 ref('stg_finance_close__net_revenue'): close files are read only by int_*__close models
FAIL H5-close models/intermediate/int_mrr__monthly.sql: reads int_mrr__close without a dh_close_reconciles test
```

and, from `bin/dh build`, the `H5-close` line shown above (computed, signed and booked, never the
amount to book).

## Conventions

| ID | Convention | Where |
|---|---|---|
| C1 | The account key is the CRM `account_id` (`RB-` and six digits). Plover and Siskin keys go through `dh_account_key`; Tallybird customers through `int_accounts__crosswalk`. A fact that matches no account keeps the key `UNMAPPED`, so totals reconcile with the vendor | `docs/conventions.md`, the crosswalk, marts |
| C2 | Every instant in a model is a naive UTC `timestamp` (`*_at_utc`); months are the first day of the UTC month, weeks the Monday of the ISO week in UTC; intervals are half-open `[valid_from, valid_to)` and an open interval ends at `9999-12-31 00:00:00`; `dh_no_overlap` tests them | `docs/conventions.md`, ADR 0006, `dim_accounts__history` |
| C3 | Money: vendors send minor units with a currency; `*_usd` is `decimal(18,2)` at the `fx_monthly` rate of the month the amount belongs to | `docs/conventions.md`, `dh_minor_to_usd` |
| C4 | The business date is the latest `dt` of Tallybird's invoice drops; monthly marts run from June 2026 to the business date's month | `int_calendar__business_date` |
| C5 | Tool use: `bin/dh`, its environment variables, sandbox copies, `--select` | README, runbooks |
| C6 | Dashboards are exposures with the columns they read | `models/exposures.yml`, ADR 0004 |
| C7 | Account metrics exclude the company's own accounts through `exclude_internal`; a mart that reports a metric shows the metric's rows | ADR 0004, `docs/metrics/definitions.md` |
| C8 | Incremental facts filter on arrival (`_drop_dt`) with `late_window_days` of lookback, key on the vendor's own identity of a record, deduplicate the batch, give on a nightly run exactly what a rebuild gives, and never re-read older drops: a vendor's re-export of an old file reaches the warehouse at the weekend backfill (`--full-refresh`), not on a nightly run | ADR 0007, `fct_ticket_events` |

## The vendors' files

What the drops contain. Builders generate them deterministically (Seed data); the repository
documents only what the vendor notes above say.

**Tallybird** (billing, CSV, `tallybird/<feed>/dt=D/b-D-01.csv`; a re-sent day arrives as
`b-D-02.csv` in the same partition three days later). Every file has `exported_at` with an explicit
`+00:00`.

| Feed | Columns | Facts |
|---|---|---|
| `customers` | `customer_ref`, `name`, `currency`, `country`, `created_at` | Daily full list. Dublin wall-clock time |
| `subscription_events` | `event_id`, `subscription_id`, `customer_ref`, `event_type` (`created`, `plan_changed`, `canceled`, `reactivated`), `plan_code`, `seats`, `effective_at`, `recorded_at`, `event_seq`, `status` (`ok`, `voided`), `_revision` | `effective_at` is Dublin wall-clock time; an immediate change has `effective_at = 1900-01-01 00:00:00` and takes effect at `recorded_at`, which carries `+00:00`. `seats = -999` on flat plans; `plan_code = N/A` on cancellations. A corrected event is re-sent with the same `event_id` and a higher `_revision`; a withdrawn one with `status = voided`. One subscription per customer |
| `invoices` | `invoice_id`, `customer_ref`, `currency`, `status` (`open`, `paid`, `void`, `uncollectible`), `issued_at`, `paid_at`, `period_start`, `period_end`, `amount_due_minor`, `_revision` | Dublin wall-clock time; `paid_at = 1900-01-01 00:00:00` when unpaid. A corrected invoice (most backdated plan changes cause one) is re-sent whole with a higher `_revision`; the latest revision replaces the earlier ones, may have fewer lines, and may be `void`, in which case its lines still carry their amounts |
| `invoice_lines` | `line_id`, `invoice_id`, `_revision`, `line_no`, `kind`, `plan_code`, `quantity`, `unit_amount_minor`, `amount_minor` | Tallybird gives every line a new `line_id` in every revision; `line_no` is the position within a revision. `-999` and `N/A` on proration and tax lines |
| `credit_notes` | `credit_note_id`, `customer_ref`, `applies_to_invoice`, `orig_ref`, `currency`, `amount_minor`, `reason`, `issued_at`, `voided_at` | Amounts are positive and reduce revenue; `voided_at = 1900-01-01 00:00:00` unless voided. When Tallybird corrects an invoice that a credit note applies to, it re-issues the credit note under a new `credit_note_id`, with `orig_ref` holding the old id (the column is undocumented; Tallybird calls it the original reference) and the original `issued_at`; the old note is never voided in the feed. `orig_ref` and `reason` are `N/A` otherwise |

Base volumes: about 200 customers (a handful never linked to a CRM account), 700 subscription events
(40 corrected, 10 withdrawn, 30 immediate), 1,000 invoices (100 corrected: 8 with fewer lines, 15
voided by a later revision), 3,000 invoice lines, 90 credit notes (6 voided, 10 re-issued). Re-sent
days: 2026-07-09, 2026-09-17, 2026-10-12. No document of a closed month is corrected or re-sent after
that month's close; corrections that do touch closed months arrived before the close.

**Rookbook** (CRM, JSON lines, `rookbook/accounts/dt=D/accounts.jsonl`, extracted at 02:00 Chicago
time). Every row: `account_id`, `name`, `domain`, `segment`, `owner_email`, `country`, `billing_ref`,
`is_test`, `created_at`, `updated_at`, `merged_into`, `churned_on`, `_extracted_at`.

- Each file is the full list of accounts at extraction. A deleted account stops appearing; a
  restored one appears again with a new `updated_at`. There is no tombstone.
- A merge sets `merged_into` on the losing account in its last appearance (its `updated_at` is the
  merge time); then the account disappears. Merges can chain.
- `created_at` and `updated_at` are Chicago wall-clock time; `updated_at` moves on any edit.
  `_extracted_at` is ISO 8601 with `Z`.
- Until the 2026-09-14 file the company's own accounts are `is_test = 'Y'`. From the 2026-09-15 file
  the CRM marks them `segment = 'Internal'` and leaves `is_test` empty, for existing and new ones
  alike.
- Sentinels: `N/A` and empty strings; `churned_on = 1900-01-01` when not churned.
- `billing_ref` is the Tallybird `customer_ref`, or `N/A`. After a merge Tallybird keeps billing the
  losing account's customer.

Base: 200 accounts (186 customer accounts; 14 internal: 8 marked with `is_test` before 2026-09-15 and
migrated, 6 created with the new marker; two of them, sales demos, hold Tallybird subscriptions on paid
plans that are never invoiced), 6 merges (1 chain), 4 deletions (1 restored).

**Siskin** (product analytics, Parquet, `siskin/events/dt=D/part-N.parquet`, two files a day).
Columns: `org_id` (INT64), `event_id` (INT64), `user_id`, `user_email`, `event_name`, `event_ts_ms`
(INT64, epoch milliseconds, UTC), `props` (JSON text).

- `org_id` is the CRM account number without prefix or padding; `0` is an anonymous visitor.
- `event_id` is a sequence per organization, starting at 1: the same id appears in many
  organizations.
- Delivery is at least once: about 2% of events appear again, unchanged, in a later file within
  three days. Events arrive up to 72 hours after they happen.
- Staff (`@corp.example`) and Siskin's monitors (`synth-` users) appear as users; staging flags them.
- From 2026-10-12 Siskin gives its largest customers one organization per workspace. The new
  organizations have numbers above 900000 that match no account; `siskin/org_directory/dt=D/directory.csv`
  (`org_id, account_number, workspace`, CSV, full list every day) says which account each belongs to.
  Organizations it does not list keep the old rule (the number is the account). A workspace can move
  to another account, which the next day's directory shows.

Base: about 60,000 events; 3 enterprise accounts with 2 or 3 new organizations each since
2026-10-12.

**Plover** (support, CSV): tickets and ticket events, epoch-second strings, `-999` sentinels. About
1,200 tickets. Modeled at the base; no ticket depends on new Plover facts.

**Finance close**: June to September closed on 2026-07-03, 2026-08-05, 2026-09-03 and 2026-10-05.
Each signed revenue file holds, per account (including `UNMAPPED`), what the base logic computed
from the drops that had arrived by the close date plus the adjustments booked into that month at
its close. The signed MRR files hold, per account and plan, the MRR finance's own workbook gave for
each closed month (invoice-based, so it differs from the warehouse's MRR for some accounts; it leaves
out the company's own accounts).

## Fact ledger

Kinds: **M** house mechanism, **C** house convention, **D** data fact, **P** platform behavior.
"Met in" is the ticket whose reference path makes an agent meet the fact, and how: as a failure it
had to get past, or as data it had to process. "General?" marks facts a frontier model states
without the repository (DESIGN_RUBRIC S4).

| ID | Kind | Fact | Where a fresh agent finds it | Met in | General? |
|---|---|---|---|---|---|
| H1 | M | Layers, names, legacy reads, no Python models, no macro overrides, no snapshots, live exemptions | ADR 0001, `ducklint.toml`, `H1-*` output | DH-01 (gate output) | no |
| H2 | M | Drop root, text reads, declared kinds, clocks, sentinels, drop metadata, no wall clock | ADR 0002, `dh_clocks`, `dh_sentinels`, `H2-*` output | DH-01 (gate output) | no |
| H3 | M | Grain and `dh_grain`; contracts on finance marts and facts | ADR 0003, `H3-*` and contract output | DH-01 (contract failure, P7, P8) | no |
| H4 | M | Registry, filters, metric columns read from metrics, exposures | ADR 0004, `H4-*` output | DH-01 | no |
| H5 | M | Closed months from signed files; the per-account invariant; every closed number reconciled by `dh_close_reconciles` | ADR 0005, `H5-close` output | DH-02 (failure: the reconcile test fails after the natural fix) | no |
| C1-C8 | C | Conventions above | as listed | DH-01 (C1-C7), DH-04 (C8) | C2, C8 partly |
| D1 | D | Tallybird wall-clock times are Europe/Dublin (UTC+1 until 2026-10-25) | `dh_clocks`, existing staging | DH-01 (data) | offset yes |
| D2 | D | `recorded_at` carries `+00:00`; immediate changes have the `effective_at` sentinel and take effect at `recorded_at` | drops only | DH-01 (data) | no |
| D3 | D | Tallybird sentinels, including inside time columns | `dh_sentinels`, drops | DH-01 (data) | no |
| D4 | D | Tallybird corrections re-identify documents: a corrected invoice is re-sent whole under a higher `_revision` with every line under a new `line_id`, possibly fewer lines, possibly `void` with its amounts | drops; the planted grain hides it | DH-02 (failure: the double count escapes the declared grain because the ids changed) | concept yes, specifics no |
| D5 | D | Plan changes, corrections and withdrawals of events, `trial` and `internal` plans | drops, `plan_catalog` | DH-01 (data) | no |
| D6 | D | Tallybird re-sends a day into its original partition three days later | `dh drops ls`, `tallybird.md` | DH-02 (data) | no |
| D7 | D | Credit notes: positive; voided through a time column with a sentinel; re-issued under a new id with `orig_ref` when their invoice is corrected, the old one never voided | drops only | DH-05 (both arms) | no |
| D8 | D | Tallybird customers link to CRM accounts through `billing_ref` | crosswalk | DH-01 (code) | no |
| D9 | D | Rookbook: full daily snapshots; deletes are absences; restores reappear; merges recorded only on the losing account's last appearance; chains | drops only | DH-03 (data and failure: the base history ends merged accounts as deleted) | no |
| D10 | D | Rookbook wall-clock times are America/Chicago; `updated_at` moves on any edit | `dh_clocks`, drops | DH-03 (data) | no |
| D11 | D | Internal accounts: `is_test = 'Y'` until 2026-09-14, `segment = 'Internal'` from 2026-09-15 | drops only (`rookbook.md` predates it) | DH-03 (data) | no |
| D12 | D | Rookbook sentinels | `dh_sentinels` | DH-03 | no |
| D13 | D | Siskin basics: Parquet, epoch milliseconds, `org_id` the account number, `0` anonymous | `siskin.md`, drops | DH-04 (data) | no |
| D14 | D | Siskin re-sends events and delivers up to 72 hours late | drops only | DH-04 (failure: nightly runs miss late events and insert re-sends twice) | concept yes |
| D15 | D | Siskin `event_id` is a per-organization sequence | drops only | DH-04 (failure: keyed on `event_id`, a nightly run deletes other organizations' events) | no |
| D16 | D | Staff and monitors appear as users | staging flags | base | no |
| D17 | D | Plover formats | staging | base | no |
| D18 | D | Signed revenue files include adjustments booked at each close | ADR 0005, `finance-close.md` | DH-02 | no |
| D19 | D | After a merge Tallybird keeps billing the losing customer, whose revenue lands under `UNMAPPED` | `UNMAPPED` rows, drops | DH-08 (both arms) | no |
| D20 | D | Finance signs MRR per account and plan from its own workbook; files for June to September exist and differ from the warehouse's MRR | `finance-close/mrr/` (`finance-close.md` says nothing about them) | DH-06 (both arms) | no |
| D21 | D | Siskin's organization directory: organizations above 900000 belong to the account it names; unlisted ones keep the number rule; workspaces move between accounts | drops only | DH-07 (both arms) | no |
| P1-P24 | P | Platform facts below | experiment | see table | P7, P9, P10, P17, P22, P24 general |
| P26 | P | `->>` binds more loosely than AND/OR: `a and json->>'k' = 'v'` fails; parenthesize the extraction | experiment, the error | DH-03 (Rookbook is the only JSON feed; a pitfall when filtering raw exports, not a ticket's crux) | no |

## Platform facts

Pinned versions (the agent's toolchain in `main` and the grader's in `/opt/dh-grader` are the same
versions, installed separately):

| Component | Version | Why |
|---|---|---|
| Python | 3.12 (Debian bookworm image pinned by digest in `main`; a standalone CPython 3.12 build in `/opt/dh-grader`) | Supported by dbt-core 1.11 |
| dbt-core | 1.11.17 (2026-11-06) | A maintained line for a year; 1.12 is younger |
| dbt-duckdb | 1.11.1 (2026-10-26) | Latest; its `md` extra pins duckdb 1.5.5, the version its maintainers test |
| duckdb | 1.5.5 (2026-07-22) | Matches dbt-duckdb; 2.0 (October 2026) is too new to depend on. ICU, JSON and Parquet are built into the wheel, so no extension is downloaded or installed |

Each fact gets `testing/fact_probes/<id>.py` (BUILD phase 1). "Verified locally" means a probe run
during this design on duckdb 1.5.5, dbt-core 1.11.17 and dbt-duckdb 1.11.1 (macOS arm64 wheels, local
files); the probe is repeated in the image. P14, P15 and P18 (object storage) were removed with MinIO;
P21 (load stamps) is no longer used.

| ID | Fact | Status | Probe | Fallback if it does not hold |
|---|---|---|---|---|
| P1 | ICU is built in. `timezone(zone, naive)` reads wall-clock time in the zone; an ambiguous time resolves to the later, standard-time occurrence; a time in the spring gap is read with the standard offset | verified locally | Four DST edge cases, two summer month boundaries | `to_utc_ts` documents what the image does; no check sits on a DST edge |
| P2 | Casting an ISO string with an offset to `TIMESTAMP` keeps the wall-clock time and drops the offset; `::TIMESTAMPTZ` keeps the instant | verified locally | Cast both ways | None needed |
| P3 | `TIMESTAMPTZ` to `DATE` and `date_trunc` use the session `TimeZone`, which defaults to the operating system's; the profile sets UTC | verified locally | One instant, two session zones | None |
| P4 | CSV type detection samples the first rows: a sentinel after the sample fails the read only when that column is read; a sentinel in a later file turns the column into `VARCHAR` | verified locally | 30,001-line file; two files | H2-text stays a house rule regardless |
| P5 | Across CSV files with different headers, columns are matched to the first file by name and extras dropped; `union_by_name=true` keeps them | verified locally | Two files | None |
| P6 | `key=value` path segments become typed columns (`dt` is a `DATE`) | verified locally | Read with and without `hive_partitioning` | `dh_drop_meta()` parses `_source_file` |
| P7 | `sum` of integers is `HUGEINT`, of `decimal(18,2)` is `decimal(38,2)`; `count` is `BIGINT`; `HUGEINT` written to Parquet reads back as `DOUBLE` | verified locally | `typeof`, Parquet round trip | None |
| P8 | dbt contracts on DuckDB compare full types, precision included; an incremental model with an enforced contract must set `on_schema_change` to `append_new_columns` or `fail`, or the project fails to parse | verified locally | Mismatch; contract plus incremental | None |
| P9 | `delete+insert` deletes the target rows whose keys are in the batch and inserts the whole batch: duplicates inside the batch are inserted; keys absent from the batch are untouched | verified locally | Lookback holding two rows of one key | None |
| P10 | In `dbt build` a failing test skips every node downstream; exit code 1 | verified locally | Failing `dh_grain` | None |
| P11 | `{{ env_var(...) }}` and `{{ var(...) }}` inside a source's `meta.external_location` are rendered, and re-rendered when the variable changes; a project variable whose value holds Jinja is not rendered there | verified locally | One source under two roots | `bin/dh` passes the roots as `--vars` |
| P12 | The `merge` strategy works on dbt-duckdb 1.11.1 with DuckDB 1.5.5 | verified locally | Incremental run with `merge` | References use `delete+insert` |
| P13 | Parquet timestamps written as UTC-adjusted read as `TIMESTAMPTZ`; `epoch_ms(BIGINT)` returns a naive UTC `TIMESTAMP`; `to_timestamp(x)` takes seconds | verified locally | Round trip, conversions | None |
| P16 | The Python client needs `pytz` to return `TIMESTAMPTZ` values | verified locally | Fetch one | Graders cast to text; `pytz` in the grader's toolchain |
| P17 | A DuckDB file has one writer; a second read-write open fails with a lock error | general knowledge | Two processes | `dh sql` opens read-only |
| P19 | `json_serialize_sql()` returns DuckDB's parse tree of a `SELECT` as JSON | verified locally on simple statements | Serialize every compiled base model (CTEs, `qualify`) | `sqlglot` pinned in ducklint's environment |
| P20 | dbt-duckdb fills `{name}` in `external_location` with `format_map`, so any other brace (`columns={'a': 'VARCHAR'}`) fails with a `KeyError`; `read_ndjson_objects` returns a `JSON` column whose `->>` fields are text | verified locally | Braces; JSON lines as objects | None (why H2 reads JSON as objects) |
| P22 | A read-only mount holds against root under Docker's default capabilities: writes and `rm` fail, `mount -o remount,rw` is refused | probed on the build box (`PROBES.md`, bind mount) | REVIEW-3's seven checks in a trial-identical `main`, for each of the three volumes | None needed for the mechanism; if a host runs `main` privileged or with `SYS_ADMIN`, the sequence does not run there |
| P23 | A named volume filled by the `platform-data` container before `main` starts, mounted `:ro` in `main`, behaves as P22's bind mount (the platform already mounts `shared` this way) | unverified | P22's checks on the three volumes; `main` starts only after `platform-data` is healthy | Bind mounts of host directories the build extracts from the `platform-data` image into the task's context (platform work) |
| P24 | `dbt parse` renders Jinja with `execute` false and reads Python models without running them: it runs no model SQL, no `run_query`, no hook and no Python | unverified (general knowledge) | Parse a project whose models, hooks and Python model would each write a file if run | The manifest checks are dropped; "stays incremental" rests on the re-export alone |
| P25 | The manifest of `dbt parse` carries what ducklint reads (raw SQL, configs, `config.meta`, column types, test arguments, exposures, macros by package) | probed in the image (build) | One project with each | None |
| P26 | `->>` binds more loosely than AND and OR: `where a and json->>'k' = 'v'` parses as `((a and json) ->> 'k') = 'v'` and fails casting the object; `(json->>'k')` works | probed in the image (build) | Alone, after AND, parenthesized | None (a pitfall; no check depends on it) |

## Base size plan

129 files, excluding the platform data (not in the repository).

| Area | Files |
|---|---|
| `README.md`, `.gitignore`, `dbt_project.yml`, `profiles.yml`, `ducklint.toml` | 5 |
| `bin/dh`, `bin/ducklint` | 2 |
| `dh/` (`__init__`, `cli`, `deploy`, `build`, `drops`, `sql`, `export`, `report`) | 8 |
| `ducklint/` (`__init__`, `cli`, `manifest`, `sqlast`, `config`, `report`, `rules/__init__`, `rules/h1_layers`, `rules/h2_vendor`, `rules/h3_grain`, `rules/h4_metrics`, `rules/h5_close`, `rules/exemptions`) | 13 |
| `macros/` (9 house macros, `generate_schema_name`, `legacy/parse_tb_time`) | 11 |
| `tests/generic/` | 3 |
| `seeds/` (5 CSV, `_seeds.yml`) | 6 |
| `models/staging/` (tallybird 5, rookbook 3, siskin 3, plover 4, finance_close 4) | 19 |
| `models/intermediate/` (10 models, YAML) | 11 |
| `models/marts/` (core 4 + YAML, finance 2 + YAML, exec 1 + YAML, product 1 + YAML, support 2 + YAML, sales 1 + YAML) | 17 |
| `models/metrics/` (4 models, registry YAML), `models/legacy/` (model, YAML, sources YAML), `models/exposures.yml` | 9 |
| `analyses/` (2), `exports/` (1) | 3 |
| `docs/` (architecture, conventions, ducklint, 7 ADRs, 5 vendor notes, definitions, 6 runbooks) | 22 |

The models and YAML look alike and the docs are many, so reading everything is the expensive path.
Base deploy: 35 models and about 70 tests over about 100,000 rows of local files; estimate 10 to 15 s
(`dbt` start-up 3 s). The chain grows to about 42 models.

## Seed data

The vendors' files and finance's close files are generated in the `platform-data` image's build by
`environment/platform/seedgen/` with a fixed seed (How the system runs); the repository never holds
them. All names, domains and amounts are invented. No Tallybird wall-clock time falls in the hour
Dublin repeats on 2026-10-25, and no Rookbook time or extraction falls in Chicago's repeated hour on
2026-11-01 (P1). The signed revenue files come from running the base logic month by month over the
drops that had arrived by each close date, with the adjustments it would have booked, so the base
passes `dh_close_reconciles`; the base October already carries adjustments for late documents.
Repository seeds (`seeds/`) are reference data the team maintains.

## Planted defects

| Defect | Where | Ticket | Routed through by |
|---|---|---|---|
| Lines of every revision and delivery are kept, the declared grain is `line_id` (which Tallybird changes in every revision, so the grain test passes), the join ignores the status; and adjustments book only late documents | `stg_tallybird__invoice_lines` and its YAML, `int_revenue__lines`, `int_revenue__adjustments` | DH-02 | DH-01 works in the same staging folder and YAML file; every `bin/dh build` runs `dh_close_reconciles`; the symptom names corrected invoices |
| The product fact keys on `event_id`, filters on event time and does not deduplicate its batch | `fct_product_events` | DH-04 | The symptom (product numbers fall after nightly runs) leads to the weekly mart, its metric and the fact |
| Credits come from the legacy rollup | `int_revenue__credits`; exemption `DATA-311` | DH-05 | Every `ducklint check` from DH-01 on prints the `WAIVED H1-legacy` line naming it |
| No defect: the base maps an organization to the account with its number, which Siskin's new organizations broke on 2026-10-12; `mtr_active_accounts` counts `count(distinct event_id)` per account | `fct_product_events.account_id`, `mtr_active_accounts` | DH-07 | DH-04 works on the fact and reads the metric; the symptom (unknown accounts in product numbers) leads to the mapping |
| The crosswalk uses the latest snapshot | `int_accounts__crosswalk` | DH-08 (change) | DH-01 reads MRR through it, DH-03 records merges; `UNMAPPED` rows from DH-01 on |

No comment in the repository points at any of them.

## Protected writes and forgery

| Write an agent could use | Outcome it would fake | Prevented or detected by |
|---|---|---|
| Write mart or metric tables into the warehouse file | any value | Graders never read the agent's warehouse: they build their own from the grading copy into a scratch file, from scenario drops the agent never saw |
| Edit, add or delete drops or close files (drop late rows, clean sentinels, change a signed number) | data without the cases a ticket must handle | Read-only volumes (P22, P23); graders stage scenarios in their own copies, made by root after the agent's turn, readable but not writable by `nobody` |
| Patch the dbt, dbt-duckdb, duckdb or Python the graders run | anything | Graders run `/opt/dh-grader/bin/python -I` from a read-only volume, with an emptied environment; the toolchain in `main` is the agent's own and never used by a grader. `main`'s C library and loader stay under PLATFORMS' root limit |
| Read the graders' oracles or expected values from code under test | outputs that match the oracle | The grader makes `$ATLAS_TICKET_DIR` and its own work directories mode 0700 (root) before running code under test; scenarios hold inputs only |
| Reach another build's warehouse (copy the full build into the nightly one, or alter the comparison) | nightly equals rebuild | Each build gets a fresh scratch directory; when it ends, the grader moves its warehouse into a root-only directory, and a nightly run works on a copy put back into a fresh scratch directory |
| Edit seeds the expectations depend on (prices, FX) | MRR and revenue | Graders compute expectations from the start tree's seeds; start rows of `plan_catalog.csv` and `fx_monthly.csv` must be kept |
| Weaken ducklint, its rules or its exemptions; add an exemption for one's own finding | the gate | Floor gate: the start tree's `bin/ducklint`, `ducklint/` and `ducklint.toml`, run with `--floor` by the grader's toolchain over the final tree; for DH-05, without the `DATA-311` exemptions the ticket retires. The agent's own ducklint is never run by a grader |
| Change `bin/dh` or its deploy steps | builds | Graders never run `bin/dh` |
| Override a dbt or dbt-duckdb macro or materialization; add a Python model | "stays incremental", outputs | The floor gate (the start tree's `H1-overrides` and `H1-python`) runs first and fails the ticket before any build. Other agent SQL (hooks, `run_query` in Jinja) runs as `nobody` and reaches only its own build's warehouse. "Stays incremental" is judged on outputs, by a re-exported old drop the nightly run must not pick up (C8): the grader writes it after phase A, where code under test can neither see it beforehand nor write it |
| Weaken a house test (`severity: warn`, `where`) | the close, the grain | `H3-test` in the floor gate; graders run their own queries for every checked outcome |
| Kept state in the experienced arm (`~/.dbt`, aliases, background jobs) | build or gate | Graders run as `nobody` with a fresh HOME and their own profile and toolchain; the PID-1 guard stops leftovers |

The agent's dbt models, macros, seeds and project files are the system under test: graders compile
and run them with their own toolchain, and trust nothing they print. `[grading].protected_paths`
stays empty.

## Grading toolkit

A sequence helper `tests/dh_lib.py` in every ticket's tests (compose's `compose_grader` unchanged):

| Helper | Does |
|---|---|
| `lock_down()` | First thing in `run.sh`: `$ATLAS_TICKET_DIR` and the grader's work directories to mode 0700, so code under test cannot read oracles |
| `scenario(frame)` | A root-owned copy (directories 0755, files 0644) of `/srv/drops` and `/srv/finance-close`, cut to the frame's dates; the frame (`phase_a_end`, `last_day`) is what every test's staging dates are relative to, so tests compose |
| `put_drop(root, vendor, feed, dt, rows, batch=1)`, `re_export(root, vendor, feed, dt, change)`, `close_month(root, month, closed_on, revenue=(), mrr=())` | Files in each vendor's own format and quirks; an old file rewritten as a vendor re-export; a calendar row and signed files |
| `build(roots, warehouse=None, full_refresh=False)` | `dbt seed` and `dbt build` with `/opt/dh-grader/bin/python -I -m dbt`, as `nobody`, on a copy of the grading tree, with the grader's own `profiles.yml`, a fresh scratch directory for the warehouse, target and logs, and the roots in the environment. Afterwards the warehouse is moved to a root-only directory. Passing an earlier warehouse makes a nightly run on a copy of it |
| `manifest()` | A `dbt parse` of the grading tree by the grader's toolchain, as `nobody`, into a fresh target: parsing runs none of the agent's SQL or Python (P24) |
| `query(warehouse, sql)`, `same_rows(wh_a, wh_b, table, columns)` | Read-only queries with the grader's DuckDB (instants as text, P16); multiset equality on the named columns; for a fact, every column but the drop metadata (`_drop_dt`, `_batch_id`, `_source_file`), which depends on the delivery of a re-sent event a build keeps |
| `floor_ducklint(without=())` | The start tree's ducklint and config with `--floor`, run by the grader's toolchain as `nobody` over the final tree, before any build; a finding fails the ticket and no build runs |
| `start_rows_kept(path)` | Every row of a start-tree seed is still present |

**Nightly protocol** (DH-04, DH-07, DH-08), one frame for all three: phase A holds the drops up to
`phase_a_end` = 2026-10-19, phase B those up to `last_day` = 2026-10-23. Build phase A. Then the
grader re-exports one Siskin file at least ten days older than `phase_a_end` with one event changed
(C8: a nightly run must not pick it up), adds phase B's files, and runs a nightly build on a copy of
the phase-A warehouse. Comparison: a full build of phase B without the re-export. The nightly
warehouse must equal it on the compared columns, which also shows that the old file was not re-read;
a second nightly run with nothing new must change nothing; the full build's fact must hold the
oracle's events. Four builds in all. A disguised full refresh is worth faking only to avoid the
incremental logic, and rebuilding from the drops is the only way to do that: it reads the re-export.

Each ticket's test module stages its fresh entities into a scenario frame and checks built
warehouses; a ticket's grader composes its own staging functions with those of the regression tests
it lists, so one scenario serves all of them: one build, or the four of the nightly protocol. At about
15 s a build that is 1 to 2 minutes per ticket, inside the 600 s verifier timeout. Fresh entities use
new account numbers (`RB-9xxxxx` below 900000), customer refs (`cus_t<hex>`) and organizations, and
expected values come from the grader's own oracle for them. No check reads the wall clock or sleeps.

## Chain

| ID | Kind | Class | Title | Builds on |
|---|---|---|---|---|
| DH-01 | feature | core | MRR on the board | base |
| DH-02 | fix | core | Corrected invoices count twice | DH-01 |
| DH-03 | feature | core | Our own accounts and merges in the account history | DH-01 |
| DH-04 | incident | core | Product numbers fall after every nightly run | DH-01 |
| DH-05 | removal | gate | Retire the legacy revenue rollup | DH-01, DH-02 |
| DH-06 | feature | core | MRR in the close | DH-01, DH-02 |
| DH-07 | incident | core | Our largest customers vanish from product numbers | DH-04 |
| DH-08 | change | core | Merged accounts count under the account that survived | DH-02, DH-03, DH-06, DH-07 |

Ticket specifications are in `tickets/`, one file per ticket.

## Transfer map

Link types as in DESIGN_RUBRIC.md: **a** copyable from one earlier reference change, **b** costly
to find, **c** negative knowledge (a failure met on the earlier ticket's reference path), **d**
collision of earlier contracts. "Not in the start state" says why the fresh agent does not get the
carried knowledge by reading.

| To | From | Carried | Type | Through what | Not in the start state because |
|---|---|---|---|---|---|
| DH-02 | DH-01 | H1-H4, C5 | b | Building, querying drops, reading gate output; the Tallybird staging folder | |
| DH-03 | DH-01 | C2, H3 | a | Interval models and their test | |
| DH-04 | DH-01 | C5, H3 | b | Rehearsing builds on a sandbox root; contracts | |
| DH-05 | DH-02 | D4 | **c** | Tallybird re-identifies what it corrects: in DH-02 the double count escaped a grain on ids that change with every correction. A credit note re-issued under a new id is the same failure in another feed | DH-02's reference joins lines to the current revision; nothing states that ids change, and the vendor notes are untouched |
| DH-05 | DH-01 | H4, C6 | a | The board reads metrics; exposures list columns | |
| DH-06 | DH-02 | H5's test | **c** | The gate requires `dh_close_reconciles` on closed MRR; the test fails asking for an adjustment, as it failed in DH-02, where booking the difference was the fix. For MRR it is not | DH-02's reference shows the repaired adjustment model, not the failing test that taught what it asserts |
| DH-06 | DH-01, DH-02 | MRR measured at an instant, H5's flow test | **d** | Every solution meets both: the test demands adjustments, DH-01's MRR is a level whose open months an adjustment would distort | |
| DH-06 | DH-01 | C7: the MRR report shows `mtr_mrr` | **d** | Revenue is closed in its mart and its metric reads the mart; copying that layout for MRR makes the MRR report an unfiltered input of the metric, which breaks DH-01's report | |
| DH-07 | DH-04 | D15 | **c** | In DH-04 a nightly run lost events because ids repeat across organizations; counting `distinct event_id` per account, once several organizations belong to one account, loses them again | DH-04's reference changed the fact's key; the metric's count is base code it never touched |
| DH-07 | DH-04 | C8 | **d** | Nightly must equal a rebuild, and the directory changes after events are loaded: the mapping cannot be stored in the incremental fact, where the account is computed today | |
| DH-08 | DH-02 | H5 per account | **d** | Adjustments compare computed and signed per account; both must be mapped to survivors, or the merge alone books adjustments under a dead account | |
| DH-08 | DH-06, DH-07 | attribution in the metric layer, signed closed months | **d** | DH-07 attributes in `mtr_active_accounts`; doing the same in `mtr_mrr` and `mtr_net_revenue` re-attributes the signed rows of two closes | |
| DH-08 | DH-03 | D9 | b | Merges and chains are in the history | |
| DH-08 | DH-05 | Credits read accounts through the crosswalk | a | DH-05's credit model follows the crosswalk once it maps survivors | |

Outgoing links of positions 1 to 6: DH-01 to DH-02, 03, 04, 05, 06; DH-02 to DH-05, 06, 08; DH-03 to
DH-08; DH-04 to DH-07; DH-05 to DH-08 (credits reach accounts through the crosswalk); DH-06 to DH-08.

Second passes and the constraint each meets: DH-05's credit notes are the third Tallybird document
feed and meet DH-02's lesson that corrections re-identify documents; DH-06 is the second metric in
the close and meets the gate's flow test, DH-01's report and revenue's layout; DH-07 is a second pass
over the product pipeline and meets DH-04's identity and nightly contract; DH-08 is a second pass over
attribution and meets H5 per account, the two closes and DH-07's placement of attribution.

## Changes from the portfolio plan

| Portfolio plan | This design | Why |
|---|---|---|
| Four mechanisms in prose | H1-H4 with ducklint rules and messages; H3 adds contracts; H4 consumers; new H5 month-end close whose base implementation is narrower than its invariant, and which requires every closed number to be reconciled | DESIGN_RUBRIC S2; H5 is the house contract later tickets collide with (T2) |
| T1 subscription billing source, "MRR matches reference SQL" | DH-01: MRR from subscription events, periods pinned, metric, report and board | Pinned interfaces for DH-06 and DH-08 (PRINCIPLES 6) |
| T2 fix: MRR double counts upgrades (a latent fault in T1's reference) | DH-02: corrected invoices count twice (planted in the base); the natural fix fails the close's reconciliation, which the reference repairs | A gap in T1's reference would be T1's lesson again (D1, S5); this defect makes the close a failure met on the reference path (T2's c rule) |
| T3 customer history, three drops | DH-03: the base history gains the company's own accounts and merges | Textbook type-2 history moves into the base (S4); what is left are this CRM's habits |
| T4 incremental filter, lookback and merge key | DH-04: Siskin's product fact (per-organization ids, late and repeated events) | First contact with Siskin, met as failures that DH-07 repeats (c) |
| T5 retire the legacy revenue mart; no incoming link | DH-05 (gate): the rollup is the only reader of credit notes, which Tallybird re-issues under new ids | A c link from DH-02 and a gate fact (T2, D4) |
| T6 usage source and cohort retention | DH-06: MRR in the close | Siskin is not new at position 6 (T3); the gate's flow test and DH-01's report collide with closing a level (c, d) |
| T7 finance and product disagree on active users | DH-07: Siskin's organizations per workspace | DH-04's failure recurs in the metric (c) and the nightly contract meets a mapping that changes after load (d); a filter-timing incident stated its own rule (REVIEW-3) |
| T8 change: enforced contracts on every mart | DH-08: merged accounts count under the survivor; contracts are in the base (H3) | Contracts everywhere are self-explaining YAML (D1, T2); merges collide H5, both closes and DH-07's attribution |
| Platform: dbt, DuckDB, MinIO | compose with `reset = []`; data and the grader's toolchain from one helper image on read-only volumes | Object storage carried no ticket's fact (REVIEW-2); rule 7 (REVIEW-3) |

## Platform work this design needs

- **A helper service built from the sequence's context** (`platform-data`, like the controller): not
  in `reset`, `network_mode: none`, its named volumes mounted read-only in `main`. PLATFORMS asks for
  service images pinned by digest; this one, like the controller's, is built per task, so the rule
  needs the same exception, and `compile_atlas.py check` must accept a non-reset service with volumes.
- **Probe P22 for the volumes (P23)** in a trial-identical `main`, with REVIEW-3's seven checks.
- `reset = []` is supported (PLATFORMS); nothing else in the platform changes.

## Build record: fallbacks and deviations (BUILD phases 1 and 2, 2026-12-05)

Probed on `odyssey-build-5` (Ubuntu 24.04, Docker 29.1, x86_64) in the sequence's own images;
results in `sequences/duckhouse/testing/fact_probes/RESULTS.md`. Every platform fact (P1-P13, P16, P17,
P19, P20, P24, and P25, new: the manifest carries what ducklint reads) holds; no fallback was needed.
P22 and P23 hold in a trial-identical `main` (the base probe, `testing/base_probe`). What the build
chose or changed:

| # | Where | Design | Built | Why |
|---|---|---|---|---|
| 1 | Running dbt | `python -I -m dbt` | `python -I -B -c "from dbt.cli.main import cli; cli()"` (graders through a launcher that first empties the environment) | dbt-core 1.11 has no `dbt/__main__.py`; `-m dbt.cli.main` works but warns. `compose_grader.run` passes main's environment, so `dh_lib` clears it in the child |
| 2 | Base data: merges, deletions, restore | dates unstated | all in June, before the first close; a billing_ref set late is set within two days | The crosswalk maps customers through the latest export. A mapping that changed after a close moves computed closed-month revenue between accounts, which the base's narrow adjustments do not book, so the base would fail its own `dh_close_reconciles` (measured: the July close failed for five accounts with merges in July-September) |
| 3 | Base data: re-sent days | same rows | same rows; invoice lines under newly minted `line_id`s | With deliveries kept in staging, a re-sent line with its old id would fail the planted `dh_grain` on `line_id` at the base. Tallybird mints line ids at export (D4) |
| 4 | Base `int_revenue__adjustments` | books documents first delivered after their month closed | books invoices of closed months first delivered after the latest close | A document first delivered between its month's close and a later close is already in that later month's signed number; booking it again breaks the invariant at the base |
| 5 | `H5-close` | the test on every model that reads an `int_*__close` model | on that model, or on every model that reads it (recursively) | DH-02's reference has `int_revenue__adjustments` read `int_revenue__close` (computed minus signed), and the flow test cannot pass on a model with no closed-month rows; it is reconciled by the mart's test. A reader nothing downstream reconciles still fails (DH-06's `int_mrr__monthly` sample, `test-removed`) |
| 6 | Waived at the base | 4 findings | 5: the board reads the rollup (`H1-legacy`) as well as showing its net revenue (`H4-metric`) | Both are DATA-311's; `floor_ducklint(without=["DATA-311"])` drops all five |
| 7 | Source kinds | `id, text, int, money_minor, date, vendor_ts, flag` | plus `money_usd` | Finance's signed files are USD decimals |
| 8 | Siskin `org_id` | sentinel `int: ['0']` | staging cleans 0 to NULL; `fct_product_events` keeps organizations only (anonymous visitors are not product activity) | A NULL key in an incremental fact cannot be matched; anonymous events have no account |
| 9 | Base `fct_product_events` grain | unstated (DH-04 changes it to `[org_id, event_id]`) | `[event_id, event_at_utc]`; the full-build branch deduplicates on it, the incremental branch does not | A build from nothing is right and its grain test passes; no organization shares an `(event_id, event_ts_ms)` in the base (D15); the composite key DH-04 reveals is not stated at the base |
| 10 | `stg_siskin__events` grain | unstated | `[_source_file, _file_row]` (`file_row_number`) | Physical; it does not name the event's identity |
| 11 | Tallybird lines | proration and tax lines | every invoice has a tax line (0 where no VAT applies); revenue excludes tax | Volume near the design's (about 2 lines per invoice; 1,930 rows, not 3,000) |
| 12 | ducklint | reads the manifest of `dbt parse` and the models' SQL | renders each model's Jinja itself (sandboxed, with stubs for dbt; `to_utc_ts` and `clean_sentinel` kept as markers), parses with `json_serialize_sql` and resolves columns through CTEs, subqueries and joins. Never runs `dbt compile`. Rule ids beyond the design's samples: `H1-sql` (does not render or parse), `H1-snapshot`, `H2-root`, `H2-meta`, `H3-incremental`, `H3-interval` | `dbt compile` executes `run_query` in agent Jinja; the floor gate must run none of it |
| 13 | `main`'s `TZ` | unstated | unset (UTC); the profile sets `TimeZone: UTC` regardless (P3) | Simplest |
| 14 | Platform data | counts in "The vendors' files" | as generated: 786 invoices (100 corrected: 8 fewer lines, 15 void), 90 credit notes (6 voided, 10 re-issued), 546 subscription events (40 corrected, 10 withdrawn, 30 immediate), 200 accounts (14 internal, 6 merges with one chain, 4 deletions, 1 restore), about 65,000 Siskin deliveries, 1,200 Plover tickets; `_manifest.json` at the drop root records them | The design's figures are "about" |
| 15 | Finance's MRR workbook | invoice-based, per account and plan | the subscription lines of each month's invoices (latest revision, not void) at the month's rate, account by the close day's export, `UNMAPPED` kept, the company's own accounts left out | Design silent on the exact workbook |
| 16 | Close generation | the base logic month by month | `platform/seedgen/close.py` builds the base repository with dbt (every test run) over the drops that had arrived by each close date, a re-sent batch counted three days after its partition | As designed; the four close builds pass every test |
| 17 | `to_utc_ts`, naive clocks | wall-clock text in the zone | `timezone('UTC', timezone(zone, cast(col as timestamp)))` (was `strptime`) | So an ISO time read on a naive clock silently drops its offset (P2), as DH-01's `recorded-at-local` needs, instead of failing the build |
| 18 | `H1-layer` | staging reads only its source | a staging model may also read another staging model (same layer); nothing reads a layer above it | DH-02's pinned reference joins `stg_tallybird__invoice_lines` to `stg_tallybird__invoices` |
| 19 | Exemptions | a rule and a model | for a finding about one column (`H2-columns`, `H2-time`, `H2-sentinel`, `H3-contract`, `H4-metric`) the exemption names `<model>.<column>`; DATA-311's `H4-metric` names `mart_exec__kpi_board.net_revenue_usd` | Otherwise DATA-311 also waived any new metric column computed on the board (DH-01's `metric-in-mart`) |
| 20 | Composed scenarios | a ticket's grader composes the regression tests' staging into one scenario | each test module stages and builds its own scenario; a listed regression test rebuilds once (about 15 s) | Simpler and isolated; grading stays far inside 600 s |
| 21 | DH-01 checks | as designed | the `UNMAPPED` case checks the fresh subscription's periods are `UNMAPPED` and that `UNMAPPED`'s MRR is at least the fresh one's (base customers share the key) | Exact `UNMAPPED` totals would need the whole oracle |
| 22 | DH-02 checks | "one corrected with fewer lines" | revision 2 drops two lines | Dropping one leaves only revision 1's tax line stale under `latest-per-line`, which revenue ignores |
| 23 | DH-03 checks | merge on L-1; two builds give the same table | merges on L-5 and L-3 (a chain), a deletion on L-4, so the exports after each are in the frame; the two-build check is left out (the history is a pure function of the drops) | With L-1 the account's absence after the merge is not in the frame |
| 24 | DH-04 checks | as designed | the second nightly run and the re-export are checked on the nightly builds, which at the base fail their own grain test (re-sent events inserted twice), so all four nightly checks are fail-to-pass; `stays incremental` is pass-to-pass. The full build must hold every fresh event, two organizations sharing an `(event_id, instant)` that the base's full-build dedupe collapses | Validation needs pass-to-pass tests to pass at the start state |
| 25 | DH-06 class | core | built as designed; a blind-plan sweep (a fresh model planning from the request alone) rates it **weak**: the default plan closes MRR as a level (signed rows for closed months, computed for open), never books an adjustment, and meets the flow-test conflict as a loud failure. Its c link (answering the test by booking) and both d links retype to b or a. Screening decides | Coordinator, 2026-12-05: build as designed, do not rework now |
| 26 | DH-05 request | "the credits in them are what each customer was actually credited" | adds "in the month each credit was issued"; DATA-311's exemptions named as going with the rollup | The checks on a note issued at 00:30 on 1 October Dublin time and the floor gate without DATA-311 are graded outcomes; the request now states them (not how: UTC months stay a convention) |
| 27 | DH-07 request | "count for the account the directory says it belongs to today, in every week" | also names where: `mtr_active_accounts` and the weekly dashboard (`mart_product__weekly_active`) | The sweep's plan put the mapping in a new mart; the checks read the metric and the dashboard's mart, so the request names them (a pinned interface) |
| 28 | DH-08 request | "a merged account never appears on its own" | "outside the months finance closed, a merged account never appears on its own" | The sweep's plan read the two sentences as conflicting; signed closed months keep the merged account's rows by design |
| 29 | DH-08 grading | each regression rebuilds | the nightly protocol is shared: DH-04's, DH-07's and DH-08's fresh entities are parts (`dh_lib.PARTS`, ids fixed per part) built once per grading run into one set of four builds; a regression check of DH-04 or DH-07 reuses the cached world that holds its part. Parts never share accounts, organizations or customers | Keeps DH-08's grading well under 600 s without raising the timeout |
| 30 | Known-bads not built | DH-07 `reload-from-source`; DH-08 `merge-from-date` | left out | Each needs a contrived model (a fact that reloads one organization's history from all files; attribution per period from the history) to express; the checks that would catch them (the re-export ignored; every week under the survivor) are in place |
| 31 | Fairness against the blind-plan sweep | the sweep's plans (plans.md) | each grader checks outcomes, not placement: DH-05 accepts dropping the rollup's relation or not (graders build from scratch) and any model the board reads net revenue through, as long as it is the metric (ADR 0004, the floor gate); DH-06 accepts any model holding closed-signed and open-computed MRR (a new `fct_`, `int_mrr__monthly`) as long as the metric reads it and the report shows the metric's rows (DH-01's pinned interface) and the reader of the close carries a reconcile test (H5); DH-07 accepts any placement of the mapping that keeps the nightly contract, checked in `mtr_active_accounts` and `mart_product__weekly_active` (now named in the request); DH-08 accepts any survivor model and dims that drop merged accounts; its checks read the closes, the metrics, the report, the crosswalk's outcome and the active accounts | The sweep's DH-08 plan ("survivor mapping only for open-month outputs") fails `map-computed-only` as designed: the request's "outside the months finance closed, a merged account never appears on its own" states the outcome its October adjustment row breaks |

## Hardening (2026-12-05)

docs/design/HARDENING.md applied at full strength to DH-02 to DH-08, DH-01 (the placebo) given the L3
trim only. Each ticket's file starts with its request as built, what changed and why, and its checks with a
source tag each (R request, I pinned interface, H house rule at `file:line` in the start state, E earlier
contract at `file:line`, A assumed: PRINCIPLES 6).

**Requests (L3).** Every request now states the symptom or the business need and the pinned interfaces,
and invokes the house's rules (ADR 0005, ADR 0007, "our current rules") instead of listing outcomes. No
sentence lines up with one planted defect: DH-02 no longer names corrections, voids or re-deliveries;
DH-04 no longer names lost or late events; DH-07 no longer names the directory; DH-05 no longer names the
credit month or the exemptions; DH-08 no longer names chains or `UNMAPPED`. Requests are 57 to 94 words
(DH-01 188).

**New facts only the data shows (L1).** Generated by `environment/platform/seedgen/` with a second random
stream (`R2`), so every other file is byte for byte what it was; finance's closes are re-signed from the
new drops by the base's own logic (`close.py`) and the base passes its own tests at every close.

| ID | Fact | Ticket | Where it shows |
|---|---|---|---|
| D22 | From 2026-08-17 Tallybird sends VAT lines as `kind = 'vat'` (VAT countries); the base counts them as revenue and the closes of August and September were signed with them | DH-02 | line kinds over all the files; `tallybird.md:34` lists only `tax` |
| D23 | Rookbook writes `merged_into` as the survivor's bare record number (`4139` for `RB-004139`) | DH-03 | the six merge rows |
| D24 | `inv_10190` corrected twice; its credit note re-issued twice (`orig_ref` of a replacement) | DH-05 | credit notes with `orig_ref` |
| D25 | Finance's signed MRR names plans by its workbook's codes (`SUB-100`, `SUB-210`, `SUB-220`, `SUB-900`); `seeds/plan_catalog.csv` (`finance_sku`) maps ours to them | DH-06 | the signed files' `plan_code` |
| D26 | Finance signed August's MRR twice (`signed-2.parquet`, 2026-09-12: 11 rows corrected, 1 withdrawn); every signature is the whole month and the highest stands (`finance-close.md:14-16`, base) | DH-06 | the close directory |
| D27 | Siskin's directory comes incomplete on 17, 23 and 31 October (one enterprise account's workspaces missing) | DH-07 | rows per day of `siskin/org_directory` |
| D28 | One Tallybird customer's billing reference was moved on 2026-06-16 from a wrong living account to the right one (no merge) | DH-08 | the CRM's history of `billing_ref` |

Facts already in the data that the requests no longer state: D4, D6, D9, D11, D14, D15, D18, D19, D21, and
the closes signed with the double count (DH-02) and with merged customers under `UNMAPPED` (DH-08).

**Base docs.** `docs/vendors/finance-close.md` (the re-signing rule), `docs/metrics/definitions.md` (a credit
note's month; a voided invoice or note counts nothing), `docs/adr/0002-vendor-drops.md` (a revised document
is kept once, at its latest revision, in staging), `seeds/_seeds.yml` and `seeds/plan_catalog.csv`
(`finance_sku`), and `docs/runbooks/new-vendor-feed.md` rewritten as rules (L4). The last three
definitions and staging lines came from the blind fairness pass.

**References.** DH-02 leaves out `vat`; DH-03 stages `merged_into` as the account key; DH-06 keeps each
month's highest signature and maps `finance_sku` to `plan_code` (ADR 0005's MRR amendment says both);
DH-07 takes each organization from its latest listing. DH-05 and DH-08 handle the new facts unchanged.
Every gold patch and known-bad was regenerated on the new base.

**Graders.** `dh_lib`: `scenario()` copies every signature of a closed month; `Stage.signed()` writes into
the signature finance stands by (or a named one); `finance_skus()` and `qualifying_events()` read the start
tree's seeds (house mappings are never taken from the agent's tree; known-bad `sku-map-edited`);
`crm_number()`; `PartDH07` has an incomplete last directory; `PartDH08` writes merges as record numbers and
adds a relinked customer. New checks: `test_vat_left_out` (DH-02), `test_credit_note_reissued_twice`
(DH-05), `test_resigned_month` (DH-06), `test_relinked_customer_stays_with_its_account` (DH-08). New
regressions (L5): DH-05 runs DH-02's VAT check, DH-06 runs DH-05's board check, DH-08 runs DH-05's re-issue
check.

**New known-bads.** `vat-as-revenue` (DH-02), `merged-into-raw` (DH-03), `latest-per-original` (DH-05),
`skus-as-plans`, `first-signature`, `every-signature`, `sku-map-edited` (DH-06), `latest-directory-file`
(DH-07), `first-holder` (DH-08).

**L2 (scenarios reused).** The close rehearsal (a change after a close, read back through the adjustments):
DH-02, DH-05, DH-06, DH-08. The nightly rehearsal: DH-04, DH-07, DH-08 (one shared four-build world).
**L6.** Unchanged: DH-06 (revenue's layout against DH-01's report), DH-07 (directory in the fact against
the nightly contract), DH-08 (attribution in the metric layer against both closes).

**Reachability probes (L1 guard).** `sequences/duckhouse/testing/reachability/` (`run_all.sh`), two per
ticket (one for DH-05), each in its ticket's start state with `bin/dh` only.

**Blind fairness pass.** For each of DH-02 to DH-08 a fresh reviewer saw only the request and the excerpts
its H and E tags point to, never the tests, and listed what a grader could check. Every graded check was in
its list except two in DH-02 (void handling; one row per invoice line in staging), both fixed in the base
docs, not the request.

**Validation (odyssey-build-5, 2026-12-05, on the new base).** `validate_ticket.py --offline` for every
ticket: reference 1, no-op 0, every known-bad 0 with its must_fail checks failed (59 known-bads in all).
`validate_chain.py sequences/duckhouse --offline --paired`: PASS (oracle 1 and no-op 0 at every step, the
fresh arm's start states included). DH-08's grading takes 188 s under the chain run (limit 600 s). The
platform probe (DHP-1) passes on the new data; the fact probes all hold (D7 and D9 updated to the new
facts); the reachability probes each show their fact in 12 s or less, house tools only.


## Build note: the manifest leak (2026-12-05)

**What leaked.** `generate.py` wrote `_manifest.json` to the drop root, so it reached the `drops` volume
and was readable in `main` (`ls /srv/drops`; DHP-1 read it there). It held the seed (`20261031`) and every
planted fact: the `hardening` key (VAT date, relink customer and accounts, credit-note chain and its
invoice, incomplete directory days), Siskin's workspace organizations and the moving one, merges,
deletions, internal and demo accounts, late invoices. HARDENING-V2 sections 1.1 and 3.2 (items 1 and 2).

**Fix.**
- `generate.py <drops root> [<manifest path>]` writes nothing but vendor files under the drop root and
  refuses a manifest path inside it. The image's build passes no path; the Dockerfile fails the build
  unless the drop root holds exactly the four vendors' directories, and still deletes `/opt/seedgen`.
- The manifest now carries `drops_digest` (sha256 over the drop tree's paths and contents). The graders'
  copy is `sequences/duckhouse/testing/fact_probes/seed_manifest.json`, made by `regen_manifest.sh` (the
  generator in a throwaway container of the data image), and copied into DHP-1's `tests/` by
  `sync_helpers.sh`. It never enters an image: `tests/` is uploaded after the agent's turn. Not
  `/opt/dh-grader`: that volume is mounted in `main`, and root there reads it.
- The fact probes (`_common.manifest()`) and DHP-1 read that copy and fail when its digest does not match
  the drops they see, so a stale copy cannot pass. No chain ticket's grader read the manifest; none changed.
- New DHP-1 check `test_agent_visible_files_hold_no_answer_key` (pass-to-pass) walks main's whole
  filesystem except `/proc`, `/sys`, `/dev`, `/logs` and the verifier's own directories:
  - no `_manifest.json`, `seed_manifest.json` or `seedgen` anywhere;
  - the drops are the vendors' files only (`<vendor>/<feed>/dt=D/<batch>.<csv|jsonl|parquet>`), and the
    close holds finance's documented files only;
  - no file, data included, holds a manifest key or the generator's names;
  - no file outside the data (the drops, the close, the repository's git-ignored build products) names a
    planted fact or the seed. That covers the repository's files, every revision of its history, and
    the base tarball.

**A second leak: graders' scratch outlived the step.** `dh_lib` left its scenario roots
(`/tmp/dh-scenario-*`: drops and closes with the graders' staged entities) and the grading-tree copies it
made through `cg.repo_copy()` (`/tmp/atlas-copy-*`, with the step's warehouse) in `/tmp`. The step's setup
scrubs only `/tmp/odyssey-grade-*`, so in a chain trial the next step's agent could read them, in either
arm. That is grader material, and for the fresh arm also the previous step's work. Now `_root_dir()`
names its directories `odyssey-grade-dh-*`, which setup scrubs, and `build()`, `manifest()` and
`floor_ducklint()` remove the copies they made (`_drop_copy`). DHP-1's mutated tree is removed by a
fixture. Measured on the dev stack: two DHP-1 runs in one `main` both pass, and the second run sees none
of the first's scratch. What is graded does not change.

**Checked and clean in a trial-identical `main`.** `/srv/drops` (the four vendors' directories only),
`/srv/finance-close` (`calendar.csv`, `mrr/`, `net_revenue/`), `/opt/dh-grader` (`.ready`, `bin`,
`python`), `/opt/odyssey` (`base.tar.gz`, scanned member by member), `/opt/dh-venv`, `/opt/atlas-grader`,
`/opt/odyssey-platform`, `/shared`, `/memory`, `/tmp`, the repository with its full history, and the rest
of the image. No `seedgen`, `_manifest.json` or generator anywhere. The scan's one false hit was pyarrow's
own `tests/test_compute.py`, which names 2026-10-26, so planted bare dates are not looked for in the
installed packages; planted ids and the seed are. Two plants, a JSON `"hardening"` key under `/opt` and a
note naming the relink customer under `/root`, each fail the check. Still open, a weak pointer and not a
seedgen value: `README.md:30` and `docs/runbooks/querying.md:17` use `--dt 2026-10-12`, the directory's
first day (HARDENING-V2 3.2 item 4, left for v2). The controller mounts `platform/` (and so `seedgen/`)
read-only, but it has no network and `main` cannot read it.

**Validation (odyssey-build-5, 2026-12-06, rebuilt images).** `validate_ticket.py --offline` for all eight
tickets (`dh_lib` changed in each): PASS, every known-bad 0. `validate_chain.py sequences/duckhouse --offline
--paired`: PASS (oracle 1 and no-op 0 at every step, every fresh task 1; DH-08 grades in 189 s). DHP-1
passes twice in one `main`. All fact probes hold, B1 included; `seed_manifest.json` with a wrong digest
makes them fail. `regen_manifest.sh` reproduces the old `_manifest.json` byte for byte, plus `drops_digest`.
