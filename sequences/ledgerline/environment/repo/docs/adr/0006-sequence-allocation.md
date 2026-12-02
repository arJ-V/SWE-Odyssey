# ADR-0006: Sequence allocation

Status: accepted

## Context

Statements, reconciliation and audits walk an account's entries in order. That needs a dense,
stable sequence per ledger account: `seq` 1, 2, 3, ... with no gaps and no reuse.

## Decision

- An entry's `seq` is allocated from `balances.next_seq` of its ledger account.
- The entries of a transaction, the new balances and the new `next_seq` values are written in
  one DynamoDB transaction, and that transaction is conditioned on `next_seq` still being the
  value that was read. A writer that loses the race reads again and retries.
- All of this is in one helper, `common/ledger_write.py`. Every ledger write goes through it;
  there is no second implementation.

## Consequences

A balance always equals the sum of its account's entries, and `ll-reconciler` checks exactly
that. `ledgerctl verify` (rule `H6-ledger-write`) fails on a DynamoDB write to `ledger_entries`
anywhere outside the helper.
