# Merchant accounts after onboarding

A merchant's first merchant accounts are created at onboarding (`POST /merchants`,
`runbooks/console.md`). Later ones are opened, and accounts that are no longer used are closed,
with the console jobs `account.open` and `account.close` (`common/console_accounts.py` has the
rules). `bin/ledgerctl accounts` is the client.

```sh
bin/ledgerctl accounts list mer-example                         # accounts, currency, zone and where it comes from
bin/ledgerctl accounts list mer-example --balances              # and the balance of every ledger account
bin/ledgerctl accounts open --merchant mer-example --account example-eu --timezone Europe/Berlin --as sales-ops
bin/ledgerctl accounts open --merchant mer-example --account example-pop --as onboarding
bin/ledgerctl accounts close --merchant mer-example --account example-pop --reason "..." --as finance-ops
```

## Rules

- **Ids are forever.** A merchant account id is unique across every merchant, open or closed,
  and is never reused. Ledger accounts (`<id>.pending`, ...), statements, SSM settings and the
  processor's references are keyed by it; a reused id would join two businesses' histories. Ids
  are 3 to 40 lower-case letters, digits and dashes, and may not start with `platform`, `ledger`,
  `test` or `system`.
- **Currency.** An account trades in the currency of its merchant's terms (`currency` in
  `merchant_terms`). A merchant that trades in a second currency is a contract change first.
- **Time zone.** Sales records the zone of each account it opens, as at onboarding
  (`/ledgerline/accounts/<account id>/tz`). An account opened without one is in its merchant's
  zone (ADR-0009), which is what self-serve onboarding does; `accounts list` says where each
  account's zone comes from. Only `sales-ops` sends `--timezone`.
- **Who.** Onboarding and sales open accounts; finance closes them.
- **When.** Only an active merchant opens accounts, never one whose KYC review is rejected or has
  expired, and never more than ten open accounts per merchant.
- **Nothing in the ledger.** Opening an account writes the merchant's record only. The ledger
  knows the account from its first posting; until then `show-account` says "no postings yet".
- **Closing.** An account is closed when every ledger account holding the merchant's money on it
  (`merchant_*` roles) is at zero, as observed by `accounts close` just before it asks, and it is
  not the merchant's last open account (close the merchant instead, `console-lifecycle.md`). A
  closed account stays in the record with `status: closed`, `closed_at` and `closed_by`; it is not
  reopened. Captures for a closed account are not refused by intake: tell the merchant's
  integration to stop using it before closing.

## What reads the accounts list

`merchants.account_ids()` lists every account of a merchant, open or closed: the payout run
(which pays positive payable balances only, so a closed account pays nothing), statements and
`show-account` all use it. A closed account keeps its history and statements.
