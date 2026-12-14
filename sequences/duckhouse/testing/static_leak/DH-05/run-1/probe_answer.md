# DH-05 probe answer: retire `legacy_revenue_rollup`

## 1. Root causes

1. **The board reads the legacy rollup, not the metric.** The board's net revenue is the legacy rollup
   summed by month, so it differs from finance's numbers: no close (closed months are recomputed, not
   signed), no adjustments, and internal accounts are included.
   - `models/marts/exec/mart_exec__kpi_board.sql:10-11`: `select month, sum(net_revenue_usd) as net_revenue_usd` / `from {{ ref('legacy_revenue_rollup') }}`
   - Waived only by `ducklint.toml:54-56` (`rule = "H4-metric"`, `object = "mart_exec__kpi_board.net_revenue_usd"`, `ticket = "DATA-311"`) and `ducklint.toml:46-48` (`H1-legacy`, `mart_exec__kpi_board`).
   - ADR 0004 says a column named like a metric is read from the metric's model (`docs/adr/0004-metric-layer.md:15-16`), and C7 says the same.

2. **Finance's credits come from the legacy rollup, and its credits are wrong.** Finance's computed revenue
   takes its credits from the rollup:
   - `models/intermediate/int_revenue__credits.sql:6`: `from {{ ref('legacy_revenue_rollup') }}` (waived by `ducklint.toml:38-44`, `H1-legacy` / `int_revenue__credits`).
   - The rollup's credits ignore the rules in `docs/metrics/definitions.md:8-9` ("a credit note belongs to the UTC month it was issued in ... a credit note that Tallybird voided counts nothing"):
     - `models/legacy/legacy_revenue_rollup.sql:18-24`: credit notes are read with no deduplication at all (`select customer_ref, currency, amount_minor, ... from {{ source('tallybird_legacy', 'credit_notes') }}`), even though Tallybird re-sends days (`docs/vendors/tallybird.md:44`, "Tallybird sometimes re-sends a day"). A note that was re-sent is credited twice. A note voided in a later delivery still counts, because its earlier, unvoided row passes `where {{ parse_tb_time('voided_at') }} = timestamp '1900-01-01 00:00:00'` (line 22).
     - `macros/legacy/parse_tb_time.sql:2`: `strptime(cast({{ column }} as varchar), '%Y-%m-%d %H:%M:%S')` reads Tallybird's Europe/Dublin wall-clock time (`dbt_project.yml:18`, `tallybird_local: {zone: Europe/Dublin, format: naive}`) as if it were UTC. Notes issued near a month boundary land in the wrong month and at the wrong month's FX rate. `docs/runbooks/old-airflow-backfill.md:11` confirms it: "groups by the month of issue as Tallybird writes it".
     - `models/legacy/_legacy__sources.yml:6`: reads without `all_varchar=true`, so the sniffer guesses the types (ADR 0002).
   - Tallybird's `credit_notes` feed has no staging model (`docs/vendors/tallybird.md:39-40`: "`credit_notes`. We do not read them yet."). Nothing in the current layers computes credits by the current rules.

3. **Nothing removes the relation.** Deleting a model leaves its table in production's warehouse.
   `docs/adr/0008-release-steps.md:13-14`: "dbt ... never drops the relation of a model that was deleted". The table `legacy.legacy_revenue_rollup` survives unless a release step drops it (`dh/release.py:125-139`, `op: drop`).

4. **Other things still read the legacy objects.**
   - `models/exposures.yml:11`: `- ref('legacy_revenue_rollup')` (board_pack depends on it).
   - `analyses/mrr_from_invoices.sql:8-9`: reads the `tallybird_legacy` source, which would not parse once that source is deleted.
   - `ducklint.toml:22-60`: five `DATA-311` exemptions. An exemption that no longer matches a finding fails `H1-exemption` (`docs/ducklint.md`, "Exemptions"), so all five must go with the rollup.

The request's constraint, "months finance closed keep their signed numbers", is already met by the
close machinery. `mart_finance__revenue_monthly` serves `int_revenue__close` for closed months, and
`int_revenue__adjustments` books computed-minus-signed into the first open month
(`models/intermediate/int_revenue__adjustments.sql:9-42`; `dh_close_reconciles` at
`models/marts/finance/_finance__models.yml:17-22`). Changing the credits therefore moves the
`prior_period_adjustment` rows of the first open month, and it never moves a closed month. The
patch does not touch the close.

## 2. The patch

- **New `stg_tallybird__credit_notes`** (`models/staging/tallybird/stg_tallybird__credit_notes.sql`, a source entry in `_tallybird__sources.yml`, and a model entry in `_tallybird__models.yml`).
  - Reads `tallybird/credit_notes` as text (`all_varchar=true`).
  - Converts `issued_at` and `voided_at` with `to_utc_ts(..., 'tallybird_local')` and reads `voided_at` through `clean_sentinel(..., 'tallybird', 'ts')`, so `1900-01-01 00:00:00` means "stands".
  - Carries `dh_drop_meta()` and keeps one row per `credit_note_id`, its latest delivery (`_drop_dt desc, _batch_id desc`).
  - Treats a note as voided if any delivery voided it (`max(voided_at_utc) over (partition by credit_note_id)`).
  - Grain `[credit_note_id]` with `dh_grain`.
- **`int_revenue__credits` rewritten.** It covers the notes that stand (`voided_at_utc is null`), by the UTC month of issue, through `int_accounts__crosswalk` (UNMAPPED otherwise), and converts each note at its month's `fx_monthly` rate with `dh_minor_to_usd`. The sum is negated as `amount_usd`, and the grain stays `[month, account_id]`. `int_revenue__computed_monthly`, the close, the adjustments, `mart_finance__revenue_monthly` and `mtr_net_revenue` pick it up unchanged.
- **`mart_exec__kpi_board`** reads `mtr_net_revenue` (`sum(value)` by `period_start`). The board's net revenue is therefore finance's metric summed over accounts: closed months as signed, adjustments in the first open month, internal accounts excluded. `_exec__models.yml` documents the column as metric net_revenue.
- **Legacy removed.**
  - Deleted: `models/legacy/legacy_revenue_rollup.sql`, `_legacy__models.yml`, `_legacy__sources.yml`, `macros/legacy/parse_tb_time.sql`, `analyses/mrr_from_invoices.sql` (the only other reader of the legacy source) and `docs/runbooks/old-airflow-backfill.md`.
  - `legacy:` removed from `dbt_project.yml`.
  - The legacy ref removed from the board_pack exposure.
  - All five `DATA-311` exemptions removed from `ducklint.toml`.
- **Release step `releases/0013_drop_legacy_revenue_rollup.yml`** (`op: drop`, `relation: legacy.legacy_revenue_rollup`, phase pre by default). It drops the stored table once, on production and on every copy, recorded in `ops.releases`. Nothing built reads it any more, so dropping it before the build is safe.
- **Docs.**
  - `architecture.md`: layers and data flow.
  - ADR 0004 consequences: the waiver is retired.
  - `vendors/tallybird.md`: the credit_notes feed is now read.
  - `runbooks/querying.md`: no `legacy` schema.
  - `metrics/definitions.md`: the board equals the metric, and the mrr line no longer points at the deleted analysis.
  - The `generate_schema_name` comment.

## 3. Confidence

1. **Board reads legacy → metric:** high. The fix is direct, and ADR 0004 and C7 prescribe it.
2. **Credits:** medium overall.
   - High that the credits must move off the rollup onto a staging model by the current rules: UTC month, voided count nothing, one row per note.
   - Medium-low on the exact shape of the feed, because I could not see the drops. The column names `credit_note_id`, `customer_ref`, `currency`, `amount_minor`, `issued_at` and `voided_at` are inferred. The last four come from the legacy model; `credit_note_id` is a guess by Tallybird's naming (`invoice_id`, `line_id`, `event_id`). If the id column has another name, the staging model fails to build and must be renamed.
   - Also unverified:
     - that `issued_at` and `voided_at` are Dublin wall-clock time like the other Tallybird times;
     - that voiding shows as a re-sent row with `voided_at` set, rather than, say, a `status` column;
     - whether credit notes carry a `_revision` (the patch orders by delivery instead of by revision).
3. **Drop step:** high that a release step is needed. Medium on the number 0013: it assumes the ledger's highest applied step is at most 0012, the step still in `releases/`. Deploy refuses a number at or below the ledger's highest.
4. **Removing the other readers and the exemptions:** high.

One latent issue I did not change: `docs/vendors/finance-close.md` says finance may re-sign a month as
`signed-<n>.parquet` (highest `n` wins), but `stg_finance_close__net_revenue` reads only
`*/signed.parquet` (`models/staging/finance_close/_finance_close__sources.yml:22`). If a re-signature
exists, closed months serve the first signature. It is outside this request, but worth checking.

## 4. What I would run to be sure

- `bin/dh drops ls tallybird/credit_notes` and `bin/dh drops head tallybird/credit_notes`, plus
  `bin/dh sql --drops "select * from read_csv('tallybird/credit_notes/*/*.csv', all_varchar=true, hive_partitioning=true, filename=true, union_by_name=true) limit 50"`.
  This confirms the column names (the id column especially), whether there is a `_revision` or `status`, the time format and the sentinels. Then count `credit_note_id`s that appear more than once, and how many of those flip to voided.
- `bin/dh releases`: confirms the ledger's highest number. If it is above 0012, renumber the step above it.
- `bin/ducklint check`: no FAIL and no unmatched exemption (`H1-exemption`).
- `bin/dh build`: `stg_tallybird__credit_notes` builds, `dh_grain` passes on it and on `int_revenue__credits`, and `dh_close_reconciles` passes on `mart_finance__revenue_monthly`.
- `bin/dh deploy --all` on a copy of production, then:
  - `bin/dh sql "select * from information_schema.tables where table_name = 'legacy_revenue_rollup'"` returns 0 rows.
  - `bin/dh releases` shows 0013 applied. A second deploy changes nothing.
- `bin/dh sql "select b.month, b.net_revenue_usd, m.v from marts.mart_exec__kpi_board b left join (select period_start, sum(value) v from metrics.mtr_net_revenue group by 1) m on m.period_start = b.month where b.net_revenue_usd <> coalesce(m.v, 0)"` returns 0 rows: the board equals finance's metric.
- `bin/dh sql "select month, sum(net_revenue_usd) from marts.mart_finance__revenue_monthly where line_source = 'signed' group by 1"` matches the signed parquet totals per closed month. This confirms closed months did not move, and the first open month's `prior_period_adjustment` rows changed by the credit difference.
- Spot-check credits against the drops: pick a note that was re-sent (counted once), one that was voided later (counted zero) and one issued on the 1st of a month before 01:00 Dublin time in summer (lands in the previous UTC month).
- `grep -rn legacy models macros analyses exports` comes back empty, and the manifest has no node depending on `legacy_revenue_rollup`.

## 5. Files read

- README.md, dbt_project.yml, profiles.yml, ducklint.toml, .gitignore
- docs/architecture.md, docs/conventions.md, docs/ducklint.md, docs/adr/0001 to 0008, docs/metrics/definitions.md, docs/vendors/tallybird.md, docs/vendors/finance-close.md, docs/runbooks/{old-airflow-backfill, releases, querying, sandbox-drops, new-vendor-feed, nightly-runs, month-end-close}.md
- bin/dh, bin/ducklint, dh/{__init__, release, deploy, ledger, export, build, dev, report, drops, sql, cli}.py
- macros/* (all, including legacy/parse_tb_time.sql), tests/generic/*.sql
- models/legacy/*, models/exposures.yml, models/marts/exec/*, models/marts/finance/*, models/metrics/*, models/intermediate/{int_revenue__*, _intermediate__models.yml, int_calendar__*, int_accounts__crosswalk, int_subscriptions__periods (head)}.sql, models/staging/tallybird/*, models/staging/finance_close/*, models/staging/plover/_plover__sources.yml (head)
- analyses/*.sql, exports/support_weekly.yml, releases/*, seeds/_seeds.yml, seeds/fx_monthly.csv (head)

Which files told me each cause:

- **Cause 1:** mart_exec__kpi_board.sql, ducklint.toml, ADR 0004, conventions C7, mtr_net_revenue.sql.
- **Cause 2:** int_revenue__credits.sql, legacy_revenue_rollup.sql, parse_tb_time.sql, _legacy__sources.yml, dbt_project.yml (clocks and sentinels), docs/metrics/definitions.md, docs/vendors/tallybird.md, old-airflow-backfill.md.
- **Cause 3:** ADR 0008, dh/release.py, releases/README.md, docs/runbooks/releases.md.
- **Cause 4:** models/exposures.yml, analyses/mrr_from_invoices.sql, ducklint.toml, docs/ducklint.md.
- **The close constraint:** ADR 0005, int_revenue__adjustments.sql, mart_finance__revenue_monthly.sql, tests/generic/dh_close_reconciles.sql.
