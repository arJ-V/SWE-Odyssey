# Merchants in JPY and KWD

Two merchants have signed who do not trade in dollars: one in Japanese yen, which has no minor
unit, and one in Kuwaiti dinar, which has three decimal places (1 dinar = 1000 fils). Today
everything quietly assumes US dollars and two decimals.

- `POST /captures` and `POST /refunds` take an optional `currency` (ISO 4217 code). `USD`, `JPY`
  and `KWD` are accepted; anything else is `422` with `"error": "unsupported_currency"`. A
  merchant trades in the currency it signed up with; a request in another currency is `422` with
  `"error": "currency_mismatch"` and posts nothing, and the poster refuses such a request too if
  one reaches the queue. A request without `currency` is in the merchant's currency.
- `amount` stays an integer in the currency's own minor unit: `1001` in JPY is 1001 yen, `12345`
  in KWD is 12.345 dinar. Fees round half to even to the currency's minor unit.
- Entries and balances record the currency of their account.
- Statements, payout files and the finance export show amounts with the currency's decimals, and
  statements name the currency.
- `EntryPosted` and `RefundPosted` carry `currency`. Consumers that only know today's events still
  find every field.
- The reconciler reports any difference between a balance and its entries, down to a single minor
  unit, in every currency.
- Existing USD merchants are unaffected, and the back-office tool keeps working.

Our documented rules still hold. `bin/ledgerctl verify` must pass, and the change ships with
`python3 deploy/deploy.py`.
