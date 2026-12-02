# Data model

All amounts are integers in minor units (ADR-0002). All timestamps are UTC, ISO 8601 with
second precision and a `Z` (`2026-01-14T09:30:00Z`).

## `ledger_entries` (key: `account_id`, `seq`)

One item per leg of a posted transaction. `account_id` is a ledger account id
(`kestrel-main.pending`); `seq` is the entry's position in that account, starting at 1 without
gaps (ADR-0006).

| Attribute | Meaning |
|---|---|
| `entry_id` | `<txn_ref>:<leg number>` |
| `txn_ref`, `txn_type` | the transaction the entry belongs to and its type (a posting rule) |
| `leg` | the account role of the leg (`merchant_pending`, ...) |
| `side`, `amount` | `debit` or `credit`, and a positive amount |
| `merchant_id`, `account`, `client_ref` | the merchant, the merchant account and the merchant's reference |
| `posted_at` | when the request was accepted (ADR-0009) |
| `payer_ref` | the payer, on capture entries |

Entries are never changed or removed (ADR-0005).

## `balances` (key: `account_id`)

One item per ledger account: `balance` (credits minus debits of all its entries), `next_seq`
(the sequence number its next entry will get), `merchant_id`, `account`, `role`, `updated_at`.

## `transactions` (key: `txn_ref`)

One item per posted transaction: `txn_type`, `merchant_id`, `account_id` (the merchant account),
`client_ref`, `amount`, `fee`, `posted_at`, `status`.

## `idempotency` (key: `key`)

One item per request the poster has handled, keyed `{merchant_id}:{client_ref}` (ADR-0003):
`status` (`posted` or `rejected`), `txn_type`, `txn_ref`, `merchant_id`, `account_id`,
`request` (the posting request as received), `result` (what posting it produced, including the
entries as written), `created_at`. `expires_at` is the table's TTL attribute.

## `recon_findings` (key: `account_id`)

One item per ledger account that did not reconcile: `status`, `balance`, `entries_sum`,
`difference`, `detected_at`, `last_seen_at` (`runbooks/reconciliation.md`).

## Statements

Objects in `s3://ll-statements` under `statements/<merchant account>/` (`runbooks/statements.md`).
