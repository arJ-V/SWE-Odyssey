# ADR 0004: one deploy per service at a time, by a leased lock

Status: accepted

## Context

Two engineers released `svc-pricing` within the same minute. Both published a version; the
alias ended on the older build and the release records disagreed with what was live.

## Decision

A deploy holds the service's lock for as long as it runs. The lock is one item in the `locks`
table, keyed by `service`:

| Attribute | Meaning |
|---|---|
| `owner` | a token only the holding deploy knows |
| `holder` | who and which release, for people reading `shipctl status` |
| `acquired_at` | epoch seconds |
| `lease_until` | epoch seconds; the holder's claim is valid until then |
| `expires_at` | the table's TTL attribute |

The rule is a lease with a heartbeat:

- The lock is acquired with a conditional write: it succeeds when no deploy holds a valid
  lease on the service.
- A lease lasts `lock_lease_sec` (`pipeline/settings.yaml`). A deploy that runs longer extends
  its own lease as it goes, with a write conditioned on still being the owner.
- A deploy gives the lock back when it ends, with a delete conditioned on its owner token, so
  it can never remove a lock that has since passed to someone else.
- Only `pipeline/lock.py` reads or writes the table.

## Consequences

`shipctl verify` (rule `H4-lock-discipline`) fails when code outside `pipeline/lock.py` uses the
locks table. The same rule keeps alias changes inside the pipeline, where the lock is held:
`create_alias`, `update_alias` and `delete_alias` appear only in `common/lambda_ops.py`, and only
code under `pipeline/` (and the history import) calls the alias helpers.
