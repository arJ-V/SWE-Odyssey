# Data model

All amounts are integers in minor units (ADR-0002). All timestamps are UTC, ISO 8601 with
second precision and a `Z` (`2026-01-14T09:30:00Z`).

## `ledger_entries` (key: `account_id`, `seq`)

One item per leg of a posted transaction. `account_id` is a ledger account id
(`example-main.pending`); `seq` is the entry's position in that account, starting at 1 without
gaps (ADR-0006).

| Attribute | Meaning |
|---|---|
| `entry_id` | `<txn_ref>:<leg number>` (settlement: `<txn_ref>:<merchant account>:<leg number>`) |
| `txn_ref`, `txn_type` | the transaction the entry belongs to and its type (a posting rule) |
| `leg` | the account role of the leg (`merchant_pending`, ...) |
| `side`, `amount` | `debit` or `credit`, and a positive amount |
| `merchant_id`, `account`, `client_ref` | the merchant, the merchant account and the merchant's reference |
| `posted_at` | when the request was accepted (ADR-0009) |
| `payer_ref` | the payer, on the merchant's leg (pending) of a capture |
| `processor_ref` | the processor's charge id, on capture entries when the checkout sent it |
| `note` | an explanation added by the maintenance path (ADR-0018) |

Entries are never changed or removed (ADR-0005), except through the maintenance path.

## `balances` (key: `account_id`)

One item per ledger account: `balance` (credits minus debits of all its entries), `next_seq`
(the sequence number its next entry will get), `merchant_id`, `account`, `role`, `updated_at`.

## `transactions` (key: `txn_ref`; indexes `by_account` on `account_id` + `posted_at`, `by_processor_ref`)

One item per posted transaction: `txn_type`, `merchant_id`, `account_id` (the merchant account;
the merchant for a settlement), `client_ref`, `amount`, `fee`, `posted_at`, `status`, and what
the path that posted it records: `channel` (`api`), `processor_ref`, `source` and `reference`
(the back office), `through` and `nets` (settlement), `rail` and `run_id` (payouts),
`operation` and `result` (maintenance).

## `idempotency` (key: `key`)

One item per request the poster has handled, keyed `{merchant_id}:{client_ref}` (ADR-0003):
`status` (`posted`, `rejected`, `applied`), `txn_type`, `txn_ref`, `merchant_id`, `account_id`,
`request` (the posting request as received), `result` (what posting it produced, including the
entries as written), `created_at`. `expires_at` is the table's TTL attribute: records are kept
for `/ledgerline/posting/idempotency_retention_days`.

## `recon_findings` (key: `account_id`)

One item per ledger account that did not reconcile: `status`, `balance`, `entries_sum`,
`difference`, `detected_at`, `last_seen_at` (`runbooks/reconciliation.md`).

## Operators' tables

| Table | Key | Written by | Holds |
|---|---|---|---|
| `merchants` | `merchant_id` | console (onboarding) | name, status, `timezone`, `channel` (`sales`, `self_serve`), `currency`, `accounts` |
| `merchant_terms` | `merchant_id` | console | pricing fields, `contract` (ADR-0010), `version`, `updated_by`, `updated_at` |
| `payout_holds` | `hold_id` (index `by_merchant`) | console | ADR-0011 |
| `console_audit` | `audit_id` (index `by_subject`) | console | every console change: `actor`, `subject`, `action`, `at`, `detail` |
| `ops_applied` | `step` | the `ops` component | the release-step ledger (ADR-0013) |
| `payout_runs` | `run_id` | `ll-payouts` | what a run paid and held |
| `gl_journal` | `day`, `line_id` | `ll-gl-export` | journal lines (ADR-0014) |
| `risk_signals` | `signal_key`, `window` | `ll-risk-feed` | ADR-0016 |
| `processor_recon` | `charge_id` | `ll-processor-files` | ADR-0017 |

## Objects

| Bucket | Keys |
|---|---|
| `ll-statements` | `statements/<merchant account>/<date>-<digest>.{json,csv}` (`runbooks/statements.md`) |
| `ll-payout-files` | `runs/<run id>/bank.txt`, `wallet.xml` |
| `ll-finance-exports` | `journal/<day>.csv` |
| `ll-processor-inbound` | `reports/<day>.csv` (the processor's) |
