# Merchant balances

What every merchant account held at the end of a UTC day, per account role
(`services/finance_reports/merchant_balances.py`).

```sh
bin/ledgerctl finance balances --date 2027-04-13
bin/ledgerctl finance balances --date 2027-04-13 --merchant mer-example --json   # with each role's movement
```

One row per merchant account, one amount column per role of `contracts/posting_rules.yaml`, headed
by the role's ledger-account suffix (`pending`, `payable`, `fees`, `clearing`, `paidout`, ...).
A role the posting rules gain is a column of the report without a change to the report. The
platform's own ledger accounts (`platform.<name>`) are listed beside the merchants
(`platform-balances.csv`), one row each.

## Rules

- A balance is the ledger's: credits less debits of the account's entries posted up to the end of
  the day (`ledger_write.signed`). `clearing` is negative: it is what the processor owes us.
- **The report is computed from the entries, never copied from `balances`.** A difference between
  the two is a reconciliation finding (`reconciliation.md`); the report must not hide it.
- The JSON keeps each role's movement on the day: opening (end of the day before), credits, debits,
  closing.
- Totals are per currency and per role, never across currencies.
- What a merchant is owed and what it can be paid are not the same: payable money of a merchant
  with an active payout hold is still payable here (ADR-0011). Use `ledgerctl frozen` for who the
  next payout run will not pay.
- The report reads every ledger account of every merchant account once; with `--merchant` only that
  merchant's.
