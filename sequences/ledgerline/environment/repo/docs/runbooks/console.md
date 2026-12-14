# The operator console

`ll-console` behind `AdminAPI`: merchants, their terms and contracts, payout holds. Teams:
`finance-ops`, `risk`, `sales-ops`, `legal`, `onboarding`, `support`
(`/ledgerline/console/operators`). `bin/ledgerctl` is the client; `--as <team>` says who acts.

```sh
bin/ledgerctl merchants list
bin/ledgerctl terms show mer-example                      # pricing fields and the contract as stored
bin/ledgerctl terms set mer-example fee_bps=120 --as sales-ops
bin/ledgerctl holds list --active                         # every active payout hold, with its reason
bin/ledgerctl holds place --merchant mer-example --reason "..." --case FIN-1234 --as finance-ops
bin/ledgerctl holds update <hold id> --reason "..." --as risk
bin/ledgerctl holds lift <hold id> --note "..." --as finance-ops
bin/ledgerctl audit terms:mer-example                     # who changed what, when
```

- Onboarding (`POST /merchants`) writes the merchant record and the standard terms. Sales
  records a time zone for each account; self-serve onboarding does not ask for one (ADR-0009).
- Legal records contract clauses with `PUT /terms/{merchant}/clauses`, as the agreement words
  them. Nothing reads them automatically (ADR-0010).
- A hold says who placed it, for which case, and why. Lift a hold only when its reason no longer
  holds; the team that placed it decides that (ADR-0011).
