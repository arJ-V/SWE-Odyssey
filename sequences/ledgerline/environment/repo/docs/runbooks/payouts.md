# Payouts

`ll-payouts` pays merchants their payable balances (what settlement moved there) on their
schedule: weekly merchants on Mondays at 06:00 UTC (`ll-payouts-weekly`), daily ones every bank
processing day (`payouts-schedules.md`). Rails, returns and reconciliation: `payouts-rails.md`,
`payouts-returns.md`, `payouts-reconciliation.md`.

```sh
bin/ledgerctl payouts run --run-id manual-2026-03-09 --merchant mer-example   # a run now, for one merchant
bin/ledgerctl payouts show manual-2026-03-09
aws s3 ls s3://ll-payout-files/runs/manual-2026-03-09/
```

- A merchant with an active payout hold is skipped entirely and listed under `held` with the
  holds that stopped it (ADR-0011).
- Every other merchant account with a positive payable balance gets a `payout` posting request
  for that balance and a line in the run's file for its rail (`payout_rail` in the merchant's
  terms): `bank.txt` (the bank's fixed-width format) or `wallet.xml` (the platform wallet). The
  formats are described in `services/payouts/files.py`.
- A run is identified by its run id; asking for the same run again pays nothing twice (the
  requests' client references are `payout-<run id>-<account>`).
- The payout itself is posted by `ll-poster` (`payout`: payable to paidout) and announced as
  `PayoutSent`.
