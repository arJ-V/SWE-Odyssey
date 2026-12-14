# 2025-03-12: Lock table throttled; stale locks on seven stacks

| Severity | Duration | Services affected | Owning team | Commander |
|---|---|---|---|---|
| deploys stopped for seven stacks (no customer impact) | 2 h 50 min | platform, payments, notify, billing-export, audit | team-platform | none until 11:05, then platform on-call |

## Summary

The DynamoDB table that holds OpenTofu's state locks, `tp-tflock`, ran out of write capacity during a
busy release morning: a scheduled `verify --all` planned every stack while a release applied stacks
three at a time. OpenTofu could still take locks after retries, but on seven stacks it could not release
them, and the applies ended with their state written and their lock left behind. Every later plan of
those stacks waited out its lock timeout and failed. Three people cleared locks in parallel, one of them
the lock of an apply that was still running; that apply's stack was saved by OpenTofu's stale-plan check.
Nothing was lost, but deploys of seven stacks stopped for almost three hours.

## Impact

- Seven stacks could not be planned or applied from 09:40 to 12:30, in dev and prod. Two releases
  waited, one of them a tier 1 change to payments.
- No state was lost or corrupted; every apply that reported success had written its state.
- One apply of `prod/payments` failed with a stale saved plan after its lock was cleared by hand while it
  ran. It changed nothing and was re-run.

## Timeline (UTC)

- **09:00** The weekly scheduled `planectl verify --all` starts: a plan of every stack, each taking and
  releasing its lock.
- **09:20** A release deploy starts, applying stacks three at a time. The lock table's writes are
  throttled; OpenTofu's calls to the table retry.
- **09:31-09:38** Seven applies finish. In each, the apply and the state write succeed, and the unlock
  fails after its retries. OpenTofu prints the failure and the lock id; the deploy job reports the stacks
  as applied.
- **09:40** The next plan of each of those stacks waits 60 seconds (`-lock-timeout=60s`) and fails:
  the state is locked by a run that has finished.
- **09:55-10:40** Three engineers from three teams see the failures and clear locks from their
  laptops, each on the stacks they care about, none announcing it. One clears the lock of `prod/payments`
  while that stack's re-run is applying.
- **10:41** The `prod/payments` apply fails: its saved plan is stale, because the state changed under
  it. Nothing is changed.
- **11:05** team-payments pages platform on-call. Commander: platform on-call. All lock clearing stops
  until the commander says otherwise.
- **11:20** The cause is found in the table's metrics: write throttling since 09:20. The commander
  decides to switch the table to on-demand capacity, announced in the room. The table is the bootstrap
  component's, not OpenTofu's.
- **11:40-12:20** The remaining stale locks are listed; for each, the run that held it is identified
  from the lock's info and confirmed finished; then the lock is removed, one by one, by platform on-call.
- **12:30** Every stack plans. The waiting releases deploy. All clear.

## What went wrong

- **The lock table was sized for one run at a time.** It had been created with a small fixed capacity
  when stacks were applied one by one. Parallel applies and a scheduled `verify --all` multiplied the
  writes.
- **A failed unlock looks like a success.** The apply and the state write succeed; only the lock
  release fails, and OpenTofu reports it as a warning-sized message at the end of a long log.
- **Anyone could clear a lock, and three people did.** Nothing said who clears locks or how to know
  that the run holding one has finished. Clearing a running apply's lock is how two applies of one
  stack overlap.
- **No incident was declared for 85 minutes.** Each team treated its stuck stack as its own problem.

## What went right

- OpenTofu refuses to apply a saved plan whose state has changed since the plan. The overlapping apply
  of `prod/payments` stopped itself.
- `planectl apply` applies the plan it has just made and checked, never a second plan
  (`docs/runbooks/apply.md`), so the stale-plan check covered every apply.
- Nobody deleted the state's digest entries in the lock table, only lock entries. The digests are how
  OpenTofu notices a state object that does not match its last write.

## Follow-ups

| Follow-up | State | Where |
|---|---|---|
| The lock table is on-demand; bootstrap creates tables on-demand | done | `deploy/components/bootstrap.py`, `deploy/support.py` (`ensure_table`) |
| Every OpenTofu call that locks waits a bounded time and fails clearly | done | `planectl/tofu.py`, `planectl/migrate.py` (`-lock-timeout=60s`) |
| Only platform on-call removes a lock, after confirming its run has ended | done | `docs/runbooks/state-locks.md` |
| Stuck deploys are an incident with a commander as soon as a second team is affected | done | ADR 0016, `docs/runbooks/deploy-blocked.md` |
| The scheduled `verify --all` does not run during the release window | done | `docs/runbooks/releases.md` |
