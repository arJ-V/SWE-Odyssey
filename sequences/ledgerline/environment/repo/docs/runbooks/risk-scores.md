# Merchant risk scores

Every merchant that is not closed gets a score per day (`risk_scores`, one row per merchant and
day), made by `ll-risk-rules` from the contract's `scores` (`services/risk_rules/risk_scores.py`).

```sh
bin/ledgerctl risk-scores list --day 2027-04-13 --band high
bin/ledgerctl risk-scores run --day 2027-04-13 --preview
```

## Rules

- A score is the sum of its components' points over the lookback (the days before and including
  the scored day), each capped. The band follows from the score (`bands`). A row keeps the band of
  the merchant's previous row, so a change of band shows without reading history.
- `card_alerts`: alerts naming the merchant, raised for an hour in the lookback, not dismissed.
- `dispute_rate` and `refund_rate`: per 10,000 of the merchant's captures in the lookback. Disputes
  come from two places, counted once per dispute: the processor's dispute reports
  (`processor_disputes`) and the ledger's dispute holds. Refund and dispute types are not listed
  anywhere: they are read from the posting rules (`services/processor_files/processor_ledger.py`),
  so a type added with its rule counts once `risk_rules` is deployed with it. Below `min_captures`
  a rate earns nothing.
- `processor_exceptions`: the merchant's open processor exceptions.
- `risk_review`: an active payout hold placed by risk. Holds of other teams do not count, and a
  score never reads a hold's reason.
- `processor_exceptions` and `risk_review` count what is open when the score is made, also for a
  past day; the other components count the lookback.
- Scoring reads the ledger, the holds and the processor's tables and writes only `risk_scores`. A
  day can be scored again; the row is replaced. `--preview` keeps nothing.
- A score is an input for risk's review, never a decision: nothing stops a payout because of a
  band.
