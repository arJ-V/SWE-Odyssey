# ADR 0009: what a customer agreed is recorded on its tenant

Status: accepted

## Context

Plans set the defaults: a quota, how renditions are kept, what support answers. Larger customers
negotiate. Those agreements used to live in sales' spreadsheets, and twice a feature shipped that
broke a promise nobody in engineering had heard of.

## Decision

The tenant record carries the customer's contract: `contract.signed` and `contract.clauses`, a
map from a short clause name to the wording that was agreed. Account management enters clauses in
the tenant console as sales and legal agree them, and changes them when a contract is renewed.
Clauses are free text: they say what the customer was promised in the customer's terms, not in
ours, and they are not validated against anything.

A contract outranks the house default it deviates from. A change to how the system treats a
tenant's storage, its deleted assets, its keys or anything else a customer may have negotiated is
checked against the clauses of every tenant before it ships, and the system then does what each
contract says.

`bin/mvctl tenants show <id>` prints a tenant's record with its contract.

## Consequences

Clauses are written for people. A feature that must act on a clause states, in the repository,
what it takes each relevant clause to mean, so that the reading is reviewed like code and does
not change when the wording of an unrelated clause does.
