# ADR-0010: Merchant terms, contracts and the finance calendar

Status: accepted (2025-03; amended when self-serve onboarding started)

## Context

Pricing used to be a constant in the code (1.5 % of every payment). Sales then signed merchants
with their own pricing, finance agreed fee minimums and caps, and legal started recording what
each agreement says beyond pricing. All of it lived in spreadsheets, and the ledger charged
everybody the same.

## Decision

- Every onboarded merchant has one row in `merchant_terms`, written only through the operator
  console (`ll-console`, docs/runbooks/console.md). Onboarding writes the standard terms of
  `contracts/default_terms.yaml`; sales and finance change a contracted merchant's pricing; every
  change is a new `version` and an entry in `console_audit`.
- The structured fields are what code reads: `fee_bps` (basis points of the gross), `fee_min`
  and `fee_cap` (per payment, minor units, either may be null), `dispute_fee` (minor units),
  `currency`, `payout_schedule`, `payout_rail`. The fee of a payment is computed from them when
  the payment is posted (`common/fees.py`) and recorded on the transaction; it is never
  recomputed later.
- `contract` holds the agreement: `msa`, `signed`, and `clauses`, a map from a clause name to its
  text. Legal records clauses as the agreement words them, with names of its own choosing. The
  console keeps the text; it does not interpret it, and no code reads it. A clause that changes
  how money moves becomes a structured field (and code) when the business decides to act on it.
- A merchant that has no terms is not onboarded: the poster rejects its payments
  (`merchant_not_onboarded`).

## The finance calendar

Finance's financial year runs from 1 April to 31 March. Finance numbers its own references per
financial year, and its month-end sheets cover the financial year to date.

## Consequences

`bin/ledgerctl terms show <merchant>` shows a merchant's terms and contract as stored;
`bin/ledgerctl audit terms:<merchant>` shows who changed what. Pricing changes take effect for
payments posted after them.
