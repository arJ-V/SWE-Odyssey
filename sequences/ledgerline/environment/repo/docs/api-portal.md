# MerchantAPI: the lists

The first three MerchantAPI routes (balance, transactions, one day's statement) are in `docs/api.md`.
This page is the lists the dashboard added later, served by `services/portal/portal_*.py` through
the function's entry point `portal_routes.py`. Every request carries `X-Merchant-Id`; an account the
merchant's record does not list is `403 not_your_account`. The portal reads the ledger and the
statement objects and never writes (ADR-0015). Amounts are minor units of the account's currency.

| Route | Items |
|---|---|
| `GET /accounts` | the merchant's accounts as its record lists them: `account_id`, `currency`, `opened_at`, `status` |
| `GET /accounts/{account_id}/payouts` | `payout_ref`, `amount`, `currency`, `posted_at`, `run_id`, `returned`, `return_id` |
| `GET /accounts/{account_id}/refunds` | `refund_ref`, `capture_ref`, `client_ref`, `amount`, `fee_returned`, `debited`, `posted_at` |
| `GET /accounts/{account_id}/disputes?status=open\|won\|lost` | `dispute_id`, `capture_ref`, `status`, `amount`, `held`, `fee`, `opened_at`, `decided_at`, `postings`; the answer also has `open` and `held` totals |
| `GET /accounts/{account_id}/statements` | `date`, `json_key`, `csv_key`, `renderings`, `built_at` |

## Where each list comes from

- **Payouts**: the payout entries of the account's `paidout` ledger account. The run is read from
  the payout's client reference (`payout-<run id>-<account>`). A payout the rail returned stays in
  the list (a return posts nothing; `runbooks/payouts-returns.md`); `returned` is true when the note
  on its entries names a return.
- **Refunds**: transactions of every type whose posting rule turns the capture rule's legs over.
  The types come from `contracts/posting_rules.yaml`, not from the portal; while there is none the
  answer is `"enabled": false` with no items, and the dashboard shows refunds as not available.
- **Disputes**: postings whose rule moves money on the account's `held` ledger account, grouped by
  the processor's dispute id. Their effect is read from the legs, so a new kind of dispute posting
  needs no portal change. With no `held` role in the posting rules the answer is
  `"enabled": false`.
- **Statements**: the statement objects ll-statements wrote (`runbooks/statements.md`), one row per
  day with the newest JSON and CSV keys; `renderings` counts the objects a day has.

## Lists and pages

| Parameter | |
|---|---|
| `limit` | items per page, 1 to 200 (default 50) |
| `since`, `until` | days, `YYYY-MM-DD`, both inclusive (not on disputes) |
| `cursor` | the previous answer's `next_cursor` |

Lists are newest first. `next_cursor` is null on the last page. A cursor is opaque, belongs to one
list of one account (anything else is `400 invalid_cursor`) and never expires: it names a position
in the append-only ledger. A malformed parameter is `400 invalid_request` with a `detail`.

`ledgerctl portal ...` (`bin/ledgerctl.d/portal.py`) calls these routes as the merchant, for
support; the client library's `PortalClient` walks the pages (`clients/python/README.md`).
