# ADR 0011: Receivables and deferred revenue

Status: accepted (2026-08)

## Context

Finance's balance sheet has two lines the warehouse did not produce: accounts receivable (what customers owe
us) and deferred revenue (what they paid or were billed for and we have not yet earned). Both lived in a
workbook rebuilt every month from Tallybird's invoice screen, and they disagreed with the warehouse in ways
nobody could explain at the audit:

- the workbook aged an invoice from its first version, the warehouse's revenue from its last, so a
  corrected invoice was owed once and billed twice, or the other way round;
- credits were applied in the workbook to the invoice they named and in revenue to the month they were
  issued, so the same credit note fell into two different months;
- the workbook's month ended when somebody ran it, two or three days into the next month, and payments made
  in those days vanished from the month they belonged to;
- collections chased invoices the CRM showed as current, because sales and finance read different lists.

## Decision

**One invoice, one definition.** Receivables read each invoice once, at its latest revision
(`stg_tallybird__invoices`, ADR 0002), through `int_ar__invoices`, which adds its account (the crosswalk,
conventions C1), its payment terms and due date, and what is owed in USD. Receivables read invoice lines
only through `int_revenue__lines`, the lines revenue counts, via `int_ar__invoice_revenue`; deferred revenue
reads every revenue line from the same model (`int_deferred__service_lines`). A receivables model that reads
Tallybird's lines or invoices another way is a second definition and does not ship: whatever revenue counts
as one line of an invoice, receivables count once.

**Credits are revenue's credits.** Receivables apply credit notes as `int_revenue__credits` has them (per
account, in the month they were issued; today the legacy rollup's credits, DATA-311), through
`int_ar__credits`, so a credit counts in the same month in revenue and in what is owed.

**Measured when revenue movements measure.** A month's receivables and deferred revenue are as they stood at
the month's last instant, or for the month in progress at the end of the business date (conventions C4):
`int_movements__months.measured_at_utc` (ADR 0010). Nothing in receivables reads the wall clock.

**What is owed.**

- An invoice is owed from its issue until it is paid (`paid_at`), at its amount due, tax included.
- A voided invoice was never owed, in any month: it leaves past months too, as it leaves revenue.
- An invoice Tallybird marks `uncollectible` stays owed and is doubtful: it is in the aging, in its bucket,
  and reserved in full.
- Every amount is in USD at the `fx_monthly` rate of the month the invoice was issued, and is not revalued
  while it is owed (conventions C3).
- Tallybird's feeds carry no refunds and no partial payments. A payment settles its invoice; a credit beyond
  what an account owes stays on the account's ledger as a negative balance (`accounts_in_credit`).

**Terms and aging.** An invoice falls due its terms after its issue; the terms are the contract template's,
by the CRM segment the account has today (`int_ar__payment_terms`: SMB 14 days, Mid-Market 30, Enterprise
45, anything else 30). Days past due count whole days from the due date to the measured instant. The buckets
(`int_ar__aging_buckets`) are current (not yet due), 1-30, 31-60, 61-90 and over 90 days past due, with
inclusive bounds that leave no day out (`tests/receivables/assert_aging_buckets_cover_every_day.sql`).

**The roll-forward.** Per account and month: opening balance, plus invoiced, less collected and credited, is
the closing balance, to the cent; each month opens where the month before closed; and the closing balance is
the aging's total less every credit up to the month (`tests/receivables/`). Months are not closed here: what
finance signed is revenue (ADR 0005), and receivables read no `int_*__close` model. A correction to an
invoice of a closed month changes what that month owed when the warehouse is next built, and the
roll-forward shows it there.

**The allowance.** The bad-debt allowance is on the revenue part of what is owed: tax on an invoice never paid
is reclaimed from the tax authority when the invoice is written off, so it is not a loss. A doubtful invoice
is reserved in full (specific); every other is reserved at its bucket's rate (general), rounded to the cent
per invoice. Finance reviews the rates every year; they live in `int_ar__aging_buckets` and nowhere else.

**Collections.** An invoice past due climbs a ladder (`int_ar__collection_stages`): reminder (1-14 days,
Tallybird's automatic email), second reminder (15-30, a call from the account owner), final notice (31-60,
finance operations), escalated (61 and over). An account with an escalated or doubtful invoice is on credit
hold (`mart_receivables__credit_holds`) until it is paid: sales sees the hold in the CRM
(`exports/crm_account_billing.yml`) and books no new order, and the product shows a billing banner
(`exports/product_accounts.yml`). The worklist (`mart_receivables__collections_worklist`) is what finance
operations' tool loads every morning.

**Deferred revenue.** A revenue line is earned evenly over its invoice's billed period (`period_start` to
`period_end`), from the month it is billed; a line with an empty period is earned when billed. What a line has
earned by an instant is rounded to the cent there, so each month's deferred revenue moves exactly: closing is
opening plus billed less recognized, per account and per plan, and the waterfall
(`mart_receivables__deferred_waterfall`) spreads exactly what is deferred at the end of the business date over
the months it will be earned in. Billed revenue is exactly the month's revenue lines
(`tests/receivables/assert_billed_is_revenue.sql`).

**Accounts.** Receivables are reported under the account the crosswalk names today, like MRR (ADR 0010); the
segment of a past month's aging is the account history's at that month's instant
(`mart_receivables__ar_aging_by_segment`), and the owner on the worklist is today's.

## Consequences

- Receivables and revenue cannot disagree about which lines an invoice has or which month a credit is in: a
  change to `int_revenue__lines` or `int_revenue__credits` reaches the aging, the allowance, the
  roll-forward and deferred revenue through one model each.
- The roll-forward and the aging are tested against each other, and every rule above has a unit test
  (`models/marts/receivables/_receivables__unit_tests.yml`); `bin/dh build --select
  path:models/marts/receivables path:models/intermediate/_receivables__models.yml path:tests/receivables`
  runs them.
- The dashboards are exposures in `models/marts/receivables/_receivables__exposures.yml`; the files sent to
  finance, finance operations, the CRM and the product are specified by ADR 0013.
