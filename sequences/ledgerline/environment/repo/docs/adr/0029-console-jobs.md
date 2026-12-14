# ADR-0029: Console jobs for merchant lifecycle

Status: accepted (2025-12)

## Context

Suspending, reinstating and closing merchants, opening accounts and recording KYC reviews were
done with scripts that wrote `merchants` directly. Two people working on one merchant overwrote
each other.

## Decision

- These changes are console jobs, invoked on `ll-console` directly (`services/console/jobs.py`);
  AdminAPI's routes stay as they are. A job checks the team as the API does and answers refusals
  with a status and a code.
- Every change of a merchant record is conditional on the `record_version` the job read and is
  written in one transaction with its audit entry (`services/console/records.py`). A change made
  meanwhile is refused with `409 changed_meanwhile`; the operator reads again.
- Account ids are never reused. A merchant is closed only when all its ledger accounts are at zero.

## Consequences

The audit never misses a change and never shows one that did not happen. A refused change is
retried by a person who has seen the new record.
