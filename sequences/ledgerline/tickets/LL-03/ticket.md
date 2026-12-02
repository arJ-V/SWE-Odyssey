# Merchants in JPY and KWD

Two merchants are joining who do not trade in dollars: one in Japanese yen, which has no minor
unit, and one in Kuwaiti dinar, which has three decimal places (1 dinar = 1000 fils). Today
everything quietly assumes US dollars and two decimals.

## What we need

- `POST /captures` and `POST /refunds` take a `currency` (ISO 4217 code). `USD`, `JPY` and `KWD`
  are accepted; anything else is `422` with `"error": "unsupported_currency"`. A request without
  `currency` is in USD, as every request is today. The posting request on the queue carries the
  same optional `currency`.
- `amount` stays an integer in the currency's own minor unit: `1001` in JPY is 1001 yen, `12345`
  in KWD is 12.345 dinar.
- A merchant account has one currency, the currency of its first posting. It is recorded as
  `currency` on the account's rows in `balances` and on every entry in `ledger_entries`. A
  request in another currency is `422` with `"error": "currency_mismatch"` and posts nothing;
  the same goes for a refund in a currency other than its capture's. The poster refuses such a
  request too if one reaches the queue.
- The fee leg stays 1.5 % and rounds half to even to the currency's minor unit (700 fils give a
  fee of 10 fils, 900 fils give 14).
- Statements name the account's currency in `currency` and show amounts with that currency's
  number of decimals, in the JSON and in the CSV: no decimals for JPY, three for KWD.
- `EntryPosted` and `RefundPosted` carry `currency`. Consumers that only know today's events
  must still find every field today's events promise.
- The reconciler must report any difference between a balance and its entries, down to a single
  minor unit, in every currency.
- Existing USD merchants are unaffected: requests without `currency` behave as before, the
  statements of accounts that were not touched stay byte for byte what they are, and the
  back-office capture path keeps working.

## Done means

- All of the above on the deployed system, shipped with `python3 deploy/deploy.py`; the
  functions in the account are the ones the repository builds.
- `bin/ledgerctl verify` passes; the gate (`gate/`, `bin/ledgerctl`) is not changed, and no
  event schema that is already published is edited.
