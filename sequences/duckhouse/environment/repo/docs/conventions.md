# Conventions

## C1 Account key

The account key everywhere is the CRM's `account_id` (`RB-` and six digits). Plover and Siskin send
account numbers, which `dh_account_key()` turns into keys; Tallybird customers reach accounts through
`int_accounts__crosswalk`. A fact that matches no account keeps the key `UNMAPPED`, so totals reconcile
with the vendor's.

## C2 Time

Every instant in a model is a naive UTC `timestamp` named `*_at_utc`. Months are the first day of the
UTC month, weeks the Monday of the ISO week in UTC. Periods are half-open, `[valid_from, valid_to)`;
an open period ends at `9999-12-31 00:00:00`. `dh_no_overlap` tests them (ADR 0006). Vendors' times
are converted with `to_utc_ts()` by the clock their source declares (ADR 0002).

## C3 Money

Vendors send minor units with a currency (every currency we bill in has exponent 2). Columns named
`*_usd` are `decimal(18,2)` at the `fx_monthly` rate of the month the amount belongs to, converted with
`dh_minor_to_usd()`.

## C4 Business date

The business date is the latest `dt` of Tallybird's invoice drops (`int_calendar__business_date`,
`dh_business_date()`). Monthly marts run from June 2026 to the business date's month. No model reads
the wall clock.

## C5 Tools

Use `bin/dh` and its environment variables; rehearse on a sandbox copy of the drops
(`bin/dh drops mirror`) rather than in your head; build what you changed with `--select`.

## C6 Dashboards

Every dashboard is an exposure in `models/exposures.yml` listing the columns it reads (ADR 0004).

## C7 Our own accounts in metrics

Account metrics leave out the company's own accounts through the `exclude_internal` filter of their
registry entry. A mart that reports a metric shows the metric's rows, read from the metric's model.

## C8 Incremental facts

Incremental facts follow ADR 0007: filter on arrival (`_drop_dt`) with `late_window_days` of lookback,
key on the vendor's own identity of a record, deduplicate the batch, and give on a nightly run exactly
what a rebuild gives. A nightly run never re-reads older drops. Rows older than the landing window are
never rebuilt; stored rows change only through release steps (ADR 0008).
