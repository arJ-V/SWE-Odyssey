# Runbook: restatements

A restatement is a change that moves a number someone has already been given: on a dashboard, in the board
pack, in a file another team imported, or in what finance signed. Most changes to the warehouse are
restatements of something. This runbook is about deciding which numbers a change moves, whether they may
move, and who has to hear about it before it ships.

## Which numbers may move

| Number | May it move? | Where the difference goes |
|---|---|---|
| An open month (revenue, MRR, receivables, product, support) | yes, at every build | nowhere: it is recomputed |
| A closed month's net revenue | never | the first open month, as `prior_period_adjustment` rows per account (ADR 0005) |
| A closed month's movements and other levels (MRR, balances) | only as the basis for that month moves; the movement models never recompute a closed month on their own | nowhere: a level books no adjustment (ADR 0010) |
| A fact's stored rows older than its landing window | only through a release step (ADR 0008) | the rows themselves; the change is recorded in the ledger |
| A file already sent (ADR 0013) | the next deploy rewrites it | the reader's next import: tell them |
| A board pack the board has seen | the next pack shows the new numbers | a note in the pack, written by finance |

- **What finance signed is finance's.** Finance signs again by adding a signature to the month
  (docs/vendors/finance-close.md); the warehouse never changes a signed number to agree with a recomputed
  one. When a defect would have changed a closed month, ship the fix and let the close's invariant carry the
  difference into the first open month (`dh_close_reconciles` checks it at every build).
- **History is not rewritten to look consistent.** A period in a history starts when the change it records
  happened, as the vendor dates it (ADR 0006); a fix to how a history is derived may move periods, and every
  reader of the history then moves with it. That is a restatement of each reader, not only of the history.

## Before the change ships

- **List what it reaches.** `bin/dh lineage <model> --down` gives every model, exposure and export below
  the change; `--column <c>` the readers that name a column (ADR 0014). Each one on that list is a number
  that may move.
- **Measure it.** Deploy the change on a copy of production and compare it with a copy deployed without it
  (docs/runbooks/releases.md, `bin/dh diff A.duckdb B.duckdb <schema.relation>`). Write down, per
  dashboard and per export, which periods moved, by how much in total, and for how many accounts. A change
  whose diff nobody looked at does not ship.
- **Separate intended from collateral.** The change was meant to move some numbers. Any other number that
  moves is either explained in the change, or is a defect of the change.
- **Ask the owner.** A metric's owner is in its registry entry (`models/metrics/_metrics__models.yml`), a
  dashboard's in its exposure, an export's in its spec. An owner who has not agreed to the movement of their
  number has not agreed to the change.
- **Pick the moment.** Nothing that moves revenue ships in close week unless finance asks for it; nothing
  that moves the board pack ships between the pack being pulled and the board meeting.

## Writing it up

The change's description carries the restatement, in this order:

1. What was wrong, in the reader's terms: which number, which periods, which accounts (counts, not names).
2. The rule that now holds, with the ADR or definition it comes from.
3. The measured movement per dashboard and per file, from the diff above.
4. Closed months: unchanged; the adjustments booked into the first open month, in total.
5. Who agreed, and who was told (each export's owner by name of the export).

If the restatement corrected data a reader had already used for a decision, it also gets a postmortem
(docs/postmortems/README.md).

## Things that are not restatements

- A new column, a new mart or a new export: nothing anybody had moves.
- A model's speed or materialization, when `bin/dh diff` of every relation it feeds shows no row moved.
- A finance re-signature of a closed month: finance restated its own numbers; the warehouse serves them
  from the next build on, and the adjustments follow from the invariant.

## Related

- The month-end close: docs/runbooks/month-end-close.md, ADR 0005.
- Release steps for stored rows: ADR 0008, docs/runbooks/releases.md.
- Export contracts and telling a file's owner: docs/runbooks/export-contracts.md.
- What we keep, for how long: ADR 0009.
- A worked case of a closed month that turned out to be wrong: docs/postmortems/2026-02-fx-seed-typo.md.
