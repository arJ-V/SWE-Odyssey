# Postmortem: a month's euro rate typed wrong in the FX seed (2026-02)

## Summary

When January 2026's rates were added to `seeds/fx_monthly.csv`, the euro's was typed with two digits swapped
(1.80 and change instead of 1.08 and change). Every euro amount of January was converted at it. Finance
closed and signed January on those numbers, and the board saw them, before anyone noticed. The fix could not
change January, and did not: the close carried the difference into February, as ADR 0005 says it must.

## Impact

- Every account billed in euros showed January net revenue about two thirds too high
  (`mart_finance__revenue_monthly`, `mtr_net_revenue`, the board's `net_revenue_usd`). Accounts billed in
  dollars and pounds were right.
- Finance signed January with the wrong numbers (ADR 0005) and the board pack of February showed them.
- After the fix, February carried one `prior_period_adjustment` row per euro account, negative, for the
  difference. Finance's February close signed them as part of February, and the March pack carried a note.
- No vendor data was wrong, and nothing was lost.

## Timeline (UTC)

| When | What |
|---|---|
| 2026-01-05 | January's rows added to the FX seed in a routine change; reviewed for format, not values. |
| 2026-02-04 | Finance closes January and signs it (`calendar.csv`, the signed file for January). |
| 2026-02-12 | The board meets on the February pack. |
| 2026-02-16 09:00 | Finance's treasury, reconciling euro receipts against invoiced revenue, finds January's euro revenue too high by a constant factor. |
| 2026-02-16 11:30 | Cause found: the January euro row. |
| 2026-02-16 15:00 | The corrected row ships (`bin/ducklint check`, `bin/dh build` pass). January keeps its signed numbers; February gains the adjustments. |
| 2026-02-17 | Finance decides to keep January as signed and let February carry the correction, and to note it in the March pack. |

## What happened

- `fx_monthly` holds finance's rate per month and currency; every `*_usd` column is converted at the rate of
  the month the amount belongs to (conventions C3, `dh_minor_to_usd()`). One wrong row is every euro amount of
  one month.
- January was open until 2026-02-04, so every build recomputed it from the wrong rate; at the close finance
  signed what the warehouse reported, as it always does (docs/runbooks/month-end-close.md).
- When the row was corrected, January's revenue as computed fell. January was closed, so it was served from
  the signature (ADR 0005), and the difference between what January computes to now and what was signed was
  booked into the first open month, account by account. `dh_close_reconciles` checked that it was, at the
  first build after the fix.

## Why it was not caught

- The seed is data that finance maintains (`seeds/_seeds.yml`: "Finance's month rates"), changed by a code
  change. Review checked that the file parsed, not that a rate was plausible.
- Nothing compares a month's rate with the month before. A rate that moves by two thirds in a month is never
  right for the currencies we bill in.
- Finance's close took the warehouse's numbers as its input, which is the design; the check that finds a wrong
  rate is on finance's side (the treasury reconciliation), and it runs after the close.

## What went well

- **The close did exactly its job.** No closed number moved, the board's January stayed what the board was
  shown, and the correction appeared once, in February, per account, with `line_source` saying what it was.
  Nobody had to edit a signed file or restate a closed month by hand.
- The fix was one row. Because every conversion goes through one macro and one seed, nothing else needed to
  change.

## Actions

| Action | State |
|---|---|
| Correct the January row | done, 2026-02-16 |
| Changes to `seeds/fx_monthly.csv` and `seeds/plan_catalog.csv` reviewed by finance data as well as by the team | done: team practice; the seeds' owner is finance (`seeds/_seeds.yml`) |
| A test that each currency's rate moves by less than a tenth from one month to the next | open |
| Add the month's rates before the month starts, so a wrong one is seen in the first week's numbers, not at the close | done: rates are added for the months ahead (`seeds/fx_monthly.csv` runs into next year) |

## Lessons

- A seed is data with an owner. A change to it is reviewed for its values by the people who own them.
- A closed month is fixed by the close, not by hand. Let the invariant carry the difference into the first
  open month; tell finance; restate nothing (docs/runbooks/restatements.md).
- The cheapest check is the one nearest the change: a comparison with last month's rate costs a line of SQL;
  finding it in a treasury reconciliation cost a closed month.
