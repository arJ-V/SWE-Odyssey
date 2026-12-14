# Runbook: replay jobs

Alert: `RelayReplayJobsStuck` (ticket): jobs are open but none sent or passed over anything for 30
minutes.

A replay job sends again the deliveries of one endpoint or subscription in a window (ADR 0016):
`dead` ones for a redrive after a receiver's outage, `succeeded` ones when a customer lost what they
received. `relay-jobs` runs one job at a time, at most 20 requests a second.

## Before a redrive

1. The receiver must be fixed. Check its breaker is closed (`relayctl breaker show EP`) and send a
   test from the portal or with `relayctl deliveries` and the mock receiver. A redrive into a failing
   receiver moves every delivery back to `dead` and bills each attempt.
2. Agree the window with the customer: when the outage started and ended, in UTC.
3. Name the support case; it becomes the job's reason.

```sh
relayctl replay create --tenant T --endpoint EP --from 2026-02-03T08:00:00Z --to 2026-02-03T14:30:00Z \
    --reason "case 1234: receiver outage"
relayctl replay show JOB        # progress: replayed, passed over, of matched
relayctl replay items JOB       # each delivery, the receiver's answer, or why it was passed over
```

## A job makes no progress

- `relayctl status`: is `relay-jobs` running, and does one instance hold `replay_jobs`?
  (docs/runbooks/singletons.md)
- `relayctl replay list --status running`: a job older than yours runs first; jobs run one at a time.
- The relay-jobs log: an error on one delivery stops the batch and the job retries it. A job that
  fails on the same delivery repeatedly needs the owning team.

## Stopping a job

`relayctl replay cancel JOB --reason "..."`. Nothing more is sent; a request in flight completes.
What was already sent stays sent.
