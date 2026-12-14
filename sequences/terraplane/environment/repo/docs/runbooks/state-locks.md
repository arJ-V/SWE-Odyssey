# Runbook: state locks

Last reviewed: 2026-04

Every OpenTofu run planectl makes against a stack's state takes a lock in the DynamoDB table
`tp-tflock` (key `LockID`), created by the bootstrap deploy component (`deploy/components/bootstrap.py`),
not by OpenTofu. A lock means "a run is reading or writing this state object; wait". planectl waits up
to 60 seconds for one (`-lock-timeout=60s` in `planectl/tofu.py` and `planectl/migrate.py`), then fails.
Why this runbook exists: `docs/postmortems/2025-03-12-lock-table-outage.md`.

## What the table holds

- A **lock entry** per state object while a run holds it: its `LockID` is the state's bucket and key,
  and its `Info` names the operation, who ran it, when, and the lock id.
- A **digest entry** per state object, always: the same `LockID` with `-md5` appended, holding the
  checksum of the state object's last write. OpenTofu compares it with the object it reads, and refuses
  to trust a state that does not match.

## Rules

1. **A lock error is first a question: is the run still going?** Most "state is locked" failures are
   another run of the same stack in progress (a deploy, a `verify --all`, a colleague's plan). Wait for
   it. A lock held by a run that has finished is rare, and it is an incident when a second team is
   affected (`docs/runbooks/deploy-blocked.md`).
2. **Only team-platform on-call removes a lock**, and only after confirming from the lock's `Info` that
   the run holding it has ended: the job or session it names has exited, and nothing else is applying
   that stack. The removal is announced in the incident room first, one lock at a time.
3. **Never remove a lock while its run may be applying.** If the run's state is unknown, wait longer.
   OpenTofu's stale-plan check stopped an overlapping apply once; it is a last line, not a plan.
4. **Never touch a digest entry.** Deleting or editing one hides exactly the mismatch it exists to show.
   A digest mismatch is a state problem, investigated as one (`docs/runbooks/state-operations.md`), never
   cleared to make a run pass.
5. **`planectl tf` does not unlock.** It runs read-only OpenTofu commands only (ADR 0006); `force-unlock`
   is not one of them. Locks are not removed with raw `tofu` from a laptop either: that is how three
   people cleared locks at once in 2025.
6. **After a lock is removed, plan before you apply.** The run that held it may have written state; the
   next plan shows what is there. If the plan of the stack is not what its code and the last known
   apply suggest, stop and treat it as a state incident.
7. **The lock table is the platform's.** Its capacity, its billing mode and its existence are the
   bootstrap component's business. Nobody adds items, indexes or a time-to-live to it.
8. **Long runs do not hold locks they do not need.** `verify --all` and `planectl drift` plan every
   stack and take every lock in turn; they are not run during a release window
   (`docs/runbooks/releases.md`).

## Reading a lock failure

The failure names the lock id and its `Info`: operation (`OperationTypePlan`, `OperationTypeApply`),
who, when, and the OpenTofu version. A plan's lock is harmless to wait for: plans are short. An apply's
lock older than the longest apply of that stack you have seen is worth asking about, in the room.

## What not to do

- Do not re-run a deploy in a loop hoping a lock clears; each run waits a minute and adds load.
- Do not delete a state object version, or the state object, to "reset" a stack: the state bucket is
  versioned, and `planectl verify` reports every version planectl did not write (ADR 0006).
