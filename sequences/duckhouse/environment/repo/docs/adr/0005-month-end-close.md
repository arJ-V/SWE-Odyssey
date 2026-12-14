# ADR 0005: Month-end close

Status: accepted (2025-10)

## Context

Finance closes a month a few days after it ends and signs, per account, that month's net revenue:
service revenue plus whatever adjustments were booked into it. Before this ADR, every rebuild
recomputed closed months, and a late invoice or a correction silently changed numbers finance had
already reported.

## Decision

- **Closed months are served from what finance signed**, never recomputed. The calendar
  (`calendar.csv`) says which months are closed; the signed files hold their numbers.
- **The invariant.** For every account, the adjustment booked into the first open month equals what we
  compute today for the closed months minus what was signed for them. Whatever changes in a closed
  month after its close shows up there, as `prior_period_adjustment` rows, and nowhere else.
- **Only `int_<entity>__close` models read the close's files.** Every model that reads an
  `int_*__close` model is reconciled by the `dh_close_reconciles` test (on itself, or on the models
  that read it): account by account, the model's closed months equal what was signed, and its first
  open month carries `prior_period_adjustment` rows equal to computed minus signed over the closed
  months. A model without `line_source` has booked nothing.

## Consequences

Closed numbers never move. `bin/dh build` prints, for an account that does not reconcile, what the
closed months compute to, what was signed and what was booked. Revenue is closed in
`mart_finance__revenue_monthly`, which `mtr_net_revenue` reads.
