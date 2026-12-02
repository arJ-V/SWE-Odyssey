# ADR-0001: Posting rules

Status: accepted

## Context

In the first release each kind of transaction had its own code that built ledger entries. Two
of them disagreed about which side the fee goes on, and nobody could say from the code alone
what a given transaction type does to the books.

## Decision

What a transaction type does to the ledger is data: `contracts/posting_rules.yaml`. A rule lists
legs; a leg is an account role, a side and an amount expression over the amounts the poster
supplies for that type (`gross`, `fee`, ...), joined with `+` and `-`.

- `ll-poster` posts only what a rule produces (`common/posting_rules.py`: `legs()`). A
  transaction type without a rule cannot be posted.
- The debit legs of a rule add up to its credit legs, for any amounts. A leg that comes out as
  zero is not written.
- Code names a transaction type only if the type has a rule.

A new kind of money movement is therefore a new rule first, and code second.

## Consequences

`ledgerctl verify` (rule `H1-posting-rules`) reads the registry and the code and fails when a
rule does not balance or when code refers to a type that has no rule. Finance reviews changes to
the registry, not to the poster.
