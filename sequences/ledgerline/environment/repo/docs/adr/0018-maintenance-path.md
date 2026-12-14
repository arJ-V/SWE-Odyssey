# ADR-0018: The maintenance path

Status: accepted (2025-06; replaces "Maintenance postings" in ADR-0005)

## Context

Data in the ledger sometimes has to change without money moving: an entry gains an attribute,
support adds an explanation, a re-encoding. Done with a script under some role that could write
the tables, each such change was a hole in "only the ledger's writers write the ledger".

## Decision

- Such a change is a *maintenance posting*: a posting request of type `maintenance` on
  `ledger.fifo`, with an `operation` and what it applies to. `ll-poster`, the ledger's writer,
  applies it (`services/poster/maintenance.py`), once per request identity, and records the
  request and its result in `transactions` like any posting.
- What a maintenance operation may set or remove on an entry is declared by the `maintenance`
  rule's `amends` in `contracts/posting_rules.yaml`; `ledger_write.amend()` refuses anything else
  and never touches what makes an entry an entry (account, sequence number, transaction, side,
  amount, time).
- Release steps and tools submit maintenance postings with `common/maintenance.py` and wait for
  them to be applied.
- A maintenance posting never moves money. A correction of money is a posting that reverses it.

## Consequences

No release step, tool or person needs write access to the ledger tables. A new kind of
maintenance is a new operation in the poster and, if it touches entry attributes, a change to
the `maintenance` rule.
