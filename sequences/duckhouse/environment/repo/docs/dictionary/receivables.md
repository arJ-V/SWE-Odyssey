# Data dictionary: receivables and deferred revenue

The models of `models/marts/receivables/` and the `int_ar__*` and `int_deferred__*` models of
`models/intermediate/`: what one row is, what it reads and who reads it. The rules are ADR 0011; the column
descriptions are in `models/marts/receivables/_receivables__models.yml` and
`models/intermediate/_receivables__models.yml`; the unit tests are in
`models/marts/receivables/_receivables__unit_tests.yml` and the balance tests in `tests/receivables/`. Money is
USD at the rate of the month an invoice was issued in (conventions C3); a month's figures are as they stood at
the instant revenue movements measure it (`int_movements__months.measured_at_utc`: the month's last instant,
or the end of the business date for the month in progress).

Lineage, from the bottom:

```
stg_tallybird__invoices (latest revision) + int_accounts__crosswalk + int_ar__payment_terms
    + int_ar__invoice_revenue (from int_revenue__lines)              -> int_ar__invoices
int_ar__invoices + int_movements__months + int_ar__aging_buckets      -> int_ar__invoice_states
int_revenue__credits                                                  -> int_ar__credits
int_revenue__lines + invoices' billed periods                         -> int_deferred__service_lines
                                                                      -> int_deferred__recognition
invoice states -> aging, aging summary, aging by segment, allowance, open invoices
invoices + credits -> roll-forward -> roll-forward summary, customer balances
open invoices + int_ar__collection_stages -> collections worklist -> credit holds
recognition -> deferred revenue, by plan, revenue recognition; service lines -> waterfall
```

To list a model's readers: `bin/dh lineage <model>` (models, exposures and exports), or
`rg "ref\('<model>'\)" models tests`.

## Rule tables

### int_ar__payment_terms

One row per CRM segment (`segment`): `terms_days`, the days after issue an invoice is due, from the contract
template the segment names; the row with `is_default` applies to any account or segment not listed. Read by
`int_ar__invoices`.

### int_ar__aging_buckets

One row per aging bucket (`bucket`, `bucket_order`): `current`, then 1-30, 31-60, 61-90 and over 90 days past
due, with inclusive bounds (`min_days_past_due`, `max_days_past_due`) and `reserve_rate`, the share of the
bucket's revenue the general allowance reserves. Read by the invoice states, the aging summary and the
allowance; `tests/receivables/assert_aging_buckets_cover_every_day.sql` checks that every day past due falls in
exactly one bucket.

### int_ar__collection_stages

One row per stage of the collections ladder (`stage`, `stage_order`): `reminder`, `second_reminder`,
`final_notice`, `escalated`, by days past due, with the `action` and who takes it (`acted_by`). An account with
an invoice in `escalated` is on credit hold. Read by the open invoices and the worklist.

## Invoices

### int_ar__invoice_revenue

One row per invoice (`invoice_id`): `revenue_lines` and `revenue_usd`, the sum of its lines in
`int_revenue__lines`. Receivables read invoice lines through this model and nowhere else, so whatever revenue
counts as an invoice's lines is what receivables count as its revenue part. Read by `int_ar__invoices`.

### int_ar__invoices

One row per invoice at its latest revision (`invoice_id`): the customer and its account through the crosswalk
(`account_id`, `UNMAPPED` when none), `currency`, Tallybird's `status` with `is_void` and `is_doubtful`
(uncollectible), when it was issued, falls due and was paid (`issued_at_utc`, `due_at_utc`, `paid_at_utc`),
the billed period, what is due (`amount_due_minor`, `amount_due_usd`: tax included) and the revenue part.
The base every receivables model starts from.

### int_ar__invoice_states

One row per reporting month and invoice owed at its measured instant (`month`, `invoice_id`): issued before
it, not paid before it, not void. `days_past_due` and the `bucket` then, `outstanding_usd` (what is due) and
`outstanding_revenue_usd` (its revenue part). Read by the aging models, the allowance and the open invoices.

### int_ar__credits

One row per month and account with credits (`month`, `account_id`): `credited_usd`, positive, as revenue
counts credit notes (`int_revenue__credits`). Receivables apply them in the month the credit note was issued.
Read by the roll-forward and `tests/receivables/assert_ar_aging_matches_rollforward.sql`.

## Aging and the allowance

### mart_receivables__ar_aging (receivables; ar_aging_snapshot)

One row per month and account owing anything at the month's instant (`month`, `account_id`): open invoices,
what is current and what is past due in each bucket, the total (`outstanding_usd`), its revenue part, what is
`doubtful_usd`, and the oldest invoice's days past due. Exported to the auditors one Parquet file per month
(`exports/ar_aging_snapshot.yml`). Read by the roll-forward summary, the collection effectiveness, DSO, the
customer balances and customer health's monthly payments score (`mart_cs__health_monthly`).

### mart_receivables__ar_aging_summary (receivables)

One row per month and bucket: what was owed, by how many invoices and accounts, and the bucket's share of the
month's total.

### mart_receivables__ar_aging_by_segment (receivables)

One row per month, segment and bucket. The segment is the account history's at the month's instant, so last
quarter's aging by segment does not change when an account changes segment today.

### mart_receivables__bad_debt_allowance (receivables; finance_receivables)

One row per month and account owing anything: the revenue part outstanding, the specific allowance
(invoices marked uncollectible, reserved in full) and the general allowance (every other invoice's revenue
part at its bucket's `reserve_rate`). The allowance is on revenue, not on tax (ADR 0011). Exported to finance's
workbook with the roll-forward.

## Roll-forward and balances

### mart_receivables__ar_rollforward (receivables; finance_receivables)

One row per month and account: opening balance, invoiced, collected, credited and closing balance, where
closing = opening + invoiced - collected - credited, to the cent
(`tests/receivables/assert_ar_rollforward_balances.sql`). The closing balance is what the aging says is
owed on invoices less every credit up to the month (`assert_ar_aging_matches_rollforward.sql`). Read by the summary, the customer
balances and finance's workbook feed.

### mart_receivables__ar_rollforward_summary (receivables)

One row per month: the roll-forward added up, with `is_closed`, invoices outstanding, past due, the allowance,
net receivables and the accounts in credit. Finance's balance-sheet page. Read by the board pack's receivables
page (`mart_exports__board_pack_receivables`) and the collection effectiveness.

### mart_receivables__customer_balances (internal)

One row per account at the end of the business date: balance, invoices outstanding, past due, open invoices,
the oldest days past due, credits to date, the last payment, average days to pay over three months, and
whether the account is on credit hold and why. The account-level view other subsystems read: the CRM's
billing fields (`mart_exports__crm_account_billing`), customer health (`mart_cs__billing_signals`) and the cash
forecast.

### mart_receivables__payment_behaviour (receivables)

One row per account and month of payment: invoices paid, on time and late, collected, average days to pay and
average days late. Read by customer health (late-payment share).

### mart_receivables__dso (receivables)

One row per month: days sales outstanding over a three-month window (owed at the instant over the three months'
invoicing, times their days), the best possible DSO (only what was not yet due) and average days delinquent
(the difference). Read by the board pack's receivables page.

### mart_receivables__collection_effectiveness (receivables)

One row per month: the collection effectiveness index, collected over what could have been collected (owed at
the start plus invoiced, less what is owed at the instant and not yet due).

### mart_receivables__cash_forecast (receivables)

One row per ISO week from the end of the business date: the collections expected, from invoices owed then
and not doubtful, each expected on its due date or after the account's recent days to pay, whichever is later.

## Collections

### mart_receivables__open_invoices (collections)

One row per invoice owed at the end of the business date: the account as the CRM has it today (name, segment,
owner), days past due, bucket and collections stage. Read by the worklist, the credit holds and the cash
forecast.

### mart_receivables__collections_worklist (collections; collections_worklist)

One row per invoice past due at the end of the business date, with its stage, the action, who acts, the
account owner and `priority_rank` (latest stage first, then the largest amount). Exported to finance
operations' dunning tool (`exports/collections_worklist.yml`), which reads it every morning.

### mart_receivables__credit_holds (collections)

One row per account on credit hold at the end of the business date: `hold_reason` (an escalated invoice, or one
marked uncollectible), the invoices on hold, the oldest due date and its days past due, and the past due amount.
Read by the customer balances and the product's account list (`mart_exports__product_accounts`).

## Deferred revenue

### int_deferred__service_lines

One row per revenue line (`line_id`): its invoice, account and plan, the month it was billed in, the service
period it pays for (its invoice's billed period: `service_start_utc`, `service_end_utc`, `service_seconds`)
and `amount_usd`. A line is earned evenly over its service period. Read by the recognition and the waterfall.

### int_deferred__recognition

One row per month and line with anything in the month (`month`, `line_id`): deferred at the month's start,
billed, earned in the month (`recognized_usd`) and deferred at its instant. Read by the deferred revenue marts.

### mart_receivables__deferred_revenue (deferred revenue)

One row per month and account: opening, billed, recognized and closing deferred revenue; closing = opening +
billed - recognized (`tests/receivables/assert_deferred_revenue_balances.sql`). What is billed here equals
the revenue lines billed in the month (`tests/receivables/assert_billed_is_revenue.sql`). Read by the revenue
recognition page.

### mart_receivables__deferred_revenue_by_plan (deferred revenue; deferred_revenue_schedule)

One row per month and plan, in our plan codes (`seeds/plan_catalog.csv`); lines that name no plan are under
`none`. Exported with the waterfall to finance's close (`exports/deferred_revenue_schedule.yml`).

### mart_receivables__deferred_waterfall (deferred revenue; deferred_revenue_schedule)

One row per month in which revenue deferred at the end of the business date will be earned
(`recognition_month`): lines, accounts and the amount.

### mart_receivables__revenue_recognition (deferred revenue)

One row per month: billed against earned, with deferred revenue at both ends and its change, and `is_closed`.
Read by the board pack's receivables page.

## Dashboards and files

| Exposure | Type | Owner | Reads |
|---|---|---|---|
| `receivables` | dashboard | Finance | aging, summary, by segment, roll-forward and summary, allowance, DSO, payment behaviour, collection effectiveness, cash forecast |
| `deferred_revenue` | dashboard | Finance | revenue recognition, deferred revenue, by plan, waterfall |
| `collections` | dashboard | Finance operations | open invoices, worklist, credit holds |

Exports: `finance_receivables`, `collections_worklist`, `deferred_revenue_schedule`, `ar_aging_snapshot`
(ADR 0013; docs/dictionary/exports.md). The exposures are in
`models/marts/receivables/_receivables__exposures.yml`.
