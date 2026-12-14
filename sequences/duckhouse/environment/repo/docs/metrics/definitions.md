# Metric definitions

What each number means, as agreed with its owner. The metric layer (ADR 0004) implements these.

## net_revenue (finance)

Invoice lines (tax excluded) less credit notes, per account and month, in USD at the month's rate
(conventions C3). An invoice belongs to the UTC month it was issued in, and so does a credit note; an
invoice or a credit note that Tallybird voided counts nothing. Months finance has closed show what
finance signed (ADR 0005). Excludes the company's own accounts.

## mrr (finance)

Monthly recurring revenue: the list price (`seeds/plan_catalog.csv`) of each active subscription's
plan, times its seats for per-seat plans, in USD at the rate of the month measured. Trials and the
internal plan count zero. Not modeled yet; `analyses/mrr_from_invoices.sql` was a first attempt from
invoices.

## active_accounts (product)

An account is active in an ISO week when it has at least one qualifying event
(`seeds/siskin_event_catalog.csv`) that week, from a user who is neither our staff nor a Siskin
monitor. `qualifying_events` counts the account's qualifying events. Excludes the company's own
accounts.

## tickets_opened (support)

Support tickets opened per account and month. Excludes the company's own accounts.

## first_response_hours (support)

Hours from a ticket's opening to an agent's first public reply, by the month the ticket was opened.
The board shows the median. Excludes the company's own accounts.
