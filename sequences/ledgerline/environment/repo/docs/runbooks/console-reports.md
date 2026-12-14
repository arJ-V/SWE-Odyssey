# Console reports: frozen merchants, payout holds, fee previews

Read-only views for finance, risk and sales, from `bin/ledgerctl`. They read the live tables the
same way the code that acts on them does, so they say what that code will do.

```sh
bin/ledgerctl frozen                                       # who the next payout run will not pay, and why
bin/ledgerctl holds-report                                 # last 30 days: holds per team, ages, untouched holds
bin/ledgerctl holds-report --since 2026-01-01 --until 2026-01-31 --team risk
bin/ledgerctl holds-report --held-on 2026-01-22            # which holds stopped which merchants that day
bin/ledgerctl fee-preview --merchant mer-example --amount 12.50 --account example-main
bin/ledgerctl fee-preview --merchant mer-example --set fee_bps=120 --set fee_cap=2000
bin/ledgerctl fee-preview --merchant mer-example --set fee_bps=120 --account example-main --since 2026-01-01
```

## Frozen merchants

One line per merchant that the payout run skips: `suspended` (its status,
`console-lifecycle.md`), `held` (one or more active payout holds, ADR-0011), or both; the teams
that hold it; since when; and the money waiting on its ledger accounts. Holds are read through
`common/holds.py` and status through the merchant record, exactly as `ll-payouts` decides; a hold
lifted through the console disappears from the view at once.

- The view says who holds a merchant, not why: read each hold (`ledgerctl holds show <id>`) before
  acting on it. A hold is lifted by the team that placed it, when its own reason no longer holds.
- `--no-money` skips the balances (one read per ledger account).

## Hold report

For a period (default: the 30 days to today): per team, the holds placed, the holds lifted and
how long those ran (median and longest, in days), and the team's holds still active. Then the
active holds by age, and the active holds nobody has changed for 30 days or more: the team that
placed each one restates it (`holds update`) or lifts it. `--as-of` counts ages to another day;
`--held-on` answers "why was this merchant not paid that day" from placement and lift times.

## Fee preview

The fee, net and entries of a capture under a merchant's terms, computed through
`common/fees.py` and the posting rules, the way the poster computes them. With `--set`, the same
amounts under the current pricing and under the proposed one; with `--account` and `--since`,
also the account's captures in the period: what they were charged (the fee recorded on each
transaction, from the terms of its day), what today's terms and the proposed terms would charge.

- Only pricing fields can be previewed: `fee_bps`, `fee_min`, `fee_cap` (`null` for none).
- A preview changes nothing. Pricing is changed with `ledgerctl terms set` and applies to
  payments posted after the change (ADR-0010).
- `--amount` takes a decimal in the merchant's currency, `--minor` minor units.

## Rules

- Reports are for deciding, not for acting in bulk: no report lifts, places or changes anything.
- Never paste a report's output into a hold's reason or a case: write what the reader needs in
  your own words.
