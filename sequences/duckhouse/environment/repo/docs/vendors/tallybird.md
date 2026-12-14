# Tallybird (billing)

Written when we connected Tallybird (2025-02). Tallybird exports one CSV batch per feed and day into
`tallybird/<feed>/dt=YYYY-MM-DD/`, named `b-<date>-<nn>.csv`. Every file has an `exported_at` column.

## Feeds we read

**customers**: the full list of customers, every day.

| Column | What |
|---|---|
| `customer_ref` | Tallybird's customer reference (`cus_...`); the CRM's `billing_ref` names it |
| `name`, `currency`, `country` | billing name, billing currency (EUR, GBP, USD), country |
| `created_at` | when the customer was created |

**invoices**: one row per invoice, sent again when it changes.

| Column | What |
|---|---|
| `invoice_id` | `inv_...` |
| `customer_ref`, `currency` | who is billed, in what |
| `status` | `open`, `paid`, `void`, `uncollectible` |
| `issued_at`, `paid_at` | issue and payment time |
| `period_start`, `period_end` | the billed service period |
| `amount_due_minor` | total due, tax included, minor units |
| `_revision` | rises when Tallybird corrects a document |

**invoice_lines**: the lines of each invoice.

| Column | What |
|---|---|
| `line_id`, `invoice_id`, `_revision` | the line, its invoice and the invoice's revision |
| `line_no` | position on the invoice |
| `kind` | `subscription`, `proration`, `tax` |
| `plan_code`, `quantity`, `unit_amount_minor`, `amount_minor` | what was billed |

## Other feeds

Tallybird also exports `subscription_events` (`event_seq` orders a subscription's events) and
`credit_notes`. We do not read them yet.

## Delivery

One batch per feed and day. Tallybird sometimes re-sends a day.
