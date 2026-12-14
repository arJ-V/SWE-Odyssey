# Payout schedules

How often a merchant is paid is in its terms (`payout_schedule`, ADR-0010): `weekly` or `daily`.
The schedules themselves, their run days and run ids, are in `contracts/payout_rails.yaml`; the
code that reads them is `services/payouts/schedules.py`.

```sh
bin/ledgerctl payout-schedule preview --date 2026-04-14          # what that day's run would pay, hold and route
bin/ledgerctl payouts show 2026-04-13                             # did that day's scheduled run happen
bin/ledgerctl payout-schedule catch-up --date 2026-04-13          # a missed run, under its own run id
bin/ledgerctl payout-schedule check                               # the registry, and terms it cannot read
```

## Rules

- Two rules start `ll-payouts`: `ll-payouts-weekly` (Mondays 06:00 UTC, `{"schedule": "weekly"}`)
  and `ll-payouts-daily` (Tuesday to Friday 06:00 UTC, `{"schedule": "daily"}`). One run a day at
  most: the Monday run pays every merchant due on Mondays, weekly and daily alike.
- A scheduled run pays the merchants whose schedule has the day among its `run_days`; a run asked
  for by name (`ledgerctl payouts run`) pays the merchants listed, whatever their schedule.
- **A run's identity is its schedule and its day**, never the time it happened to start: `2026-04-13`,
  `daily-2026-04-14`. The payout requests of a run carry `payout-<run id>-<account>` as their client
  reference, so a run started again for the same day (a retried invocation, a catch-up) asks for
  the same payouts under the same identities and the poster pays them once (ADR-0003).
- A run is never made ahead of its day: `catch-up` and `{"schedule": ..., "date": ...}` refuse a
  future date.
- Terms without `payout_schedule` are weekly. A value the registry does not list is read as weekly
  and reported by `payout-schedule check`: correct the terms (`ledgerctl terms set`), do not add a
  schedule to the registry to match a typo.
- A new schedule is a registry entry, a rule in `deploy/components/payouts.py` and `RULE_DAYS` in
  `schedules.py`, changed together (the tests check that they agree).

## Preview

`preview` decides as the run does: schedule, merchant status, active payout holds through
`common/holds.py` (ADR-0011), the rail through `services/payouts/rails.py`, the payable balance of
each merchant account. A merchant shown `held` lists its holds; read them (`ledgerctl holds show`)
before asking the team that placed them. The balances are read when you ask: settlement can still
move money to payable before the run.
