# Data dictionary: exports

The files the warehouse sends (`exports/*.yml`) and the models of `models/marts/exports/` shaped for them.
The rules are ADR 0013; how to add, change and retire a file is docs/runbooks/export-contracts.md; the code is
`dh/export.py`. Each spec's header comment says who reads the file and how. Column descriptions are in
`models/marts/exports/_exports__models.yml`, the exposures (one of type `application` per file) in
`models/marts/exports/_exports__exposures.yml`.

Every file is written by `bin/dh deploy` (component `exports`) under the lake (`DH_LAKE_ROOT`) at the spec's
`path`, after the models are built; a nightly run writes none. `bin/dh explain exports/<name>.yml` prints a
spec and the exposures that use it.

## The files

| Spec | Format and path | Key | Owner | Reads | Exposure |
|---|---|---|---|---|---|
| `support_weekly` | csv, `support/support_weekly.csv` | - | support operations | `mart_support__sla_weekly` | (predates ADR 0013: names only) |
| `board_pack` | csv sections, `board/board_pack/` | per section | finance data | five pages, below | `board_pack_file` |
| `crm_account_billing` | jsonl, `crm/account_billing.jsonl` | `account_id` | sales operations | `mart_exports__crm_account_billing` | `crm_account_billing_sync` |
| `product_accounts` | parquet, `product/accounts.parquet` | `org_id` | product engineering | `mart_exports__product_accounts` | `product_account_list` |
| `finance_workbook_mrr` | csv per month, `finance/workbook_mrr/month=YYYY-MM-DD/` | `month, account_id, plan_code` | finance data | `mart_exports__finance_workbook_mrr` | `finance_workbook_mrr_feed` |
| `finance_receivables` | csv sections, `finance/receivables/` | `month, account_id` | finance data | `mart_receivables__ar_rollforward`, `mart_receivables__bad_debt_allowance` | `finance_receivables_feed` |
| `collections_worklist` | csv, `finance/collections_worklist.csv` | `invoice_id` | finance operations | `mart_receivables__collections_worklist` | `collections_tool` |
| `deferred_revenue_schedule` | parquet sections, `finance/deferred_revenue/` | per section | finance data | `mart_receivables__deferred_revenue_by_plan`, `mart_receivables__deferred_waterfall` | `deferred_revenue_schedule` |
| `ar_aging_snapshot` | parquet per month, `audit/ar_aging/month=YYYY-MM-DD/` | `month, account_id` | finance data, for the auditors | `mart_receivables__ar_aging` | `ar_aging_snapshot` |

### board_pack

Finance assembles the board pack from it the morning before the board meets (the second Thursday). One CSV
per page:

| Section | Model | Key |
|---|---|---|
| `kpis` | `mart_exec__kpi_board` | `month` |
| `revenue_by_account` | the legacy rollup, under the spec's `exemption` (DATA-311) | `month, account_id` |
| `growth` | `mart_movements__growth_kpis` | `month` |
| `arr` | `mart_movements__arr_bridge_quarterly` | `quarter_start` |
| `receivables` | `mart_exports__board_pack_receivables` | `month` |

The pages' columns are the spec's; what each means is in the dictionary of the model's area
(docs/dictionary/core.md for the board, docs/dictionary/movements.md for growth and ARR).

### crm_account_billing

Rookbook imports it every morning and updates each account by `account_id`. It refuses the whole file for one
row naming an account it does not hold, so the file carries exactly the accounts the CRM holds, ours left out,
each one with zeros when there is nothing to report (so a balance that went to zero clears in the CRM).
docs/postmortems/2026-05-crm-export-outage.md is why.

### product_accounts

The product reads it every night for plan gating and the billing banner. One row per account the CRM holds,
keyed by Siskin's organization number (the account number without `RB-` and its padding,
docs/vendors/siskin.md), with the plans the
account pays for, whether it pays, whether it is on credit hold and whether it is ours.

### finance_workbook_mrr

MRR per month, account and plan, one CSV per month, for the workbook finance reviews before it signs a close.
The numbers are revenue movements' (ADR 0010: one basis); plans are ours (`seeds/plan_catalog.csv`).

### ar_aging_snapshot

The aging per account at each month's instant, one Parquet file per month, kept for the auditors. Every deploy
rewrites every month's file; a closed month's file must come out the same unless a release changed what was
owed then (a restatement: docs/runbooks/restatements.md).

## The models

### mart_exports__living_accounts (internal)

One row per account the CRM still holds (`account_id`): the account's current period of the account history
(`dim_accounts__history`), when its status is not `deleted`, with its name and region as the CRM has them today
(`dim_accounts`), `status` and `status_since_utc`, segment, owner, billing reference and `is_internal`. Every
file the CRM imports, and every list keyed on CRM accounts, reads its accounts from here (ADR 0013, "The CRM").
Read by `mart_exports__crm_account_billing` and `mart_exports__product_accounts`; its unit test
(`living_accounts_are_the_ones_the_crm_holds`) is in `models/marts/receivables/_receivables__unit_tests.yml`.

### mart_exports__crm_account_billing (crm_account_billing)

One row per living account that is not ours: `as_of_date` (the business date), the receivables at its end
from `mart_receivables__customer_balances` (balance, past due, open invoices, the oldest days past due, the last
payment, credit hold and its reason), and `closing_mrr_usd`, the subscription MRR at the close of the latest
month from revenue movements. Contract enforced.

### mart_exports__product_accounts (product_accounts)

One row per Siskin organization number (`org_id`) of a living account: `account_id`, `segment`, `plan_codes`
(the plans with MRR at the close of the latest month, ordered and comma-separated), `is_paying`, `is_on_credit_hold` (from
`mart_receivables__credit_holds`) and `is_internal`. Contract enforced.

### mart_exports__finance_workbook_mrr (finance_workbook_mrr)

One row per month, account and plan: `is_closed` (finance's calendar), `opening_mrr_usd` and
`closing_mrr_usd`, from `mart_movements__account_plan_months`. Contract enforced.

### mart_exports__board_pack_receivables (board_pack)

One row per month: `is_closed`, receivables (`mart_receivables__ar_rollforward_summary`), past due and its share,
DSO (`mart_receivables__dso`), the allowance and deferred revenue (`mart_receivables__revenue_recognition`).
Contract enforced.

## Checks the deploy makes

For every spec, before any file is written: the model exists and lives where exports may read (marts or
metrics, or an `exemption`), every listed column exists with the listed type (names only for specs that list
names), and no two rows share the `key`. One refusal fails the component and leaves the lake as it was. The
`dh` tests for these refusals are `tests/dh/test_export.py`.
