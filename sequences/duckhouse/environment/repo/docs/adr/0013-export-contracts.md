# ADR 0013: Export contracts

Status: accepted (2026-09)

## Context

The warehouse started sending files to other tools with one CSV for support operations' spreadsheet
(`exports/support_weekly.yml`). By the summer of 2026 five teams wanted files, and the first two attempts
went wrong the same way:

- a column renamed in a mart silently disappeared from a file finance's workbook read by position, and the
  workbook summed the wrong column for a week;
- the CRM import of account fields failed every morning for four days, because the file named two accounts
  Rookbook had deleted and Rookbook refuses the whole file for one bad row;
- a file built straight from a staging view sent Tallybird's raw sentinels to the product.

## Decision

**An export is a spec.** Every file the warehouse sends is one `exports/<name>.yml`, written by
`bin/dh deploy` (component `exports`, `dh/export.py`) into the lake (`DH_LAKE_ROOT`) after the models are
built. The spec names the model, the format (`csv` with a header, `parquet`, or `jsonl`: one JSON object per
line), the path, and the reader (`owner`). A spec with `sections` writes one file per section into a
directory (the board pack's pages); `partition_by` writes one file per value (`month=YYYY-MM-DD/`).

**Exports read marts and metrics.** A spec's model is under `models/marts/` or `models/metrics/`, never
staging, intermediate or legacy: what leaves the warehouse has passed every layer's rules and its grain test.
A spec that must read anything else carries an `exemption` naming its ticket, as `ducklint.toml` does, and
the exemption ends with the ticket. Today one does: the board pack's revenue-by-account page reads
`legacy_revenue_rollup` (DATA-311).

**The columns are a contract.** A spec lists its columns in file order with their DuckDB types. The deploy
refuses an export whose model lacks a column or has it with another type; a model shaped for one export is a
`mart_exports__<export>` with an enforced dbt contract (`models/marts/exports/`), so the types are pinned in
the model and in the spec and the two must agree. Changing a column of an export is a change for its reader:
tell the owner before it ships. Specs from before this ADR may list names only; their types are not checked.

**Keys.** A spec whose reader updates rows by a key declares `key`; the deploy refuses a file in which two
rows share it.

**All or nothing.** Every spec is checked before any file is written; one refusal fails the component and
leaves the lake as it was. Each file is written beside its target and moved into place, so a reader never
sees half a file.

**The CRM.** Every file the CRM imports, and every list keyed on CRM accounts for another tool, carries only
the accounts the CRM holds: `mart_exports__living_accounts`, the accounts whose current period in the account
history is not `deleted`. The CRM's billing fields (`exports/crm_account_billing.yml`) are one row per such
account that is not ours, with zeros for an account without billing, so a balance that went to zero clears.

**Finance.** Finance's workbook reads MRR per month, account and plan (`exports/finance_workbook_mrr.yml`) as
revenue movements report it (ADR 0010: one basis), one file per month, and the receivables roll-forward and
allowance per account (`exports/finance_receivables.yml`). Plans in the feed are ours (`plan_code`,
`seeds/plan_catalog.csv`).

**Exposures.** Every export is an exposure of type `application` in
`models/marts/exports/_exports__exposures.yml`, with the models it reads and the columns it sends, so the
manifest's lineage (and `rg <model>`) finds the files a model feeds. Keep the exposure in step with its spec.

| Export | Reader | Reads |
|---|---|---|
| `support_weekly` | support operations' spreadsheet | `mart_support__sla_weekly` |
| `board_pack` | finance, for the board | `mart_exec__kpi_board`, `legacy_revenue_rollup` (DATA-311), `mart_movements__growth_kpis`, `mart_movements__arr_bridge_quarterly`, `mart_exports__board_pack_receivables` |
| `crm_account_billing` | Rookbook's morning import | `mart_exports__crm_account_billing` |
| `product_accounts` | the product's nightly job | `mart_exports__product_accounts` |
| `finance_workbook_mrr` | finance's workbook | `mart_exports__finance_workbook_mrr` |
| `finance_receivables` | finance's workbook | `mart_receivables__ar_rollforward`, `mart_receivables__bad_debt_allowance` |
| `collections_worklist` | finance operations' dunning tool | `mart_receivables__collections_worklist` |
| `deferred_revenue_schedule` | finance's close | `mart_receivables__deferred_revenue_by_plan`, `mart_receivables__deferred_waterfall` |
| `ar_aging_snapshot` | the auditors | `mart_receivables__ar_aging` |

## Consequences

- A model change that breaks a file fails the deploy, not the reader's morning.
- Retiring a model means retiring or rewiring the exports that read it: the spec and its exposure name it.
- Exports run on every deploy, after the models; a nightly run does not write them.
