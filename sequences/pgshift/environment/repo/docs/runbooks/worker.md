# Runbook: the worker

`bin/worker` runs jobs from the `jobs` table with two threads (`FOR UPDATE SKIP LOCKED`; architecture.md). It
issues invoices (`IssueInvoiceJob`), reprices drafts, refreshes balances at night, sends dunning letters and
reminders, plans holds, and reconciles and prunes partner events.

## Is the worker stuck?

```sql
SELECT job_class, status, locked_by, locked_at, now() - locked_at AS running_for, attempts
  FROM jobs WHERE status = 'running' ORDER BY locked_at;
SELECT job_class, count(*), min(run_at) FROM jobs WHERE status = 'queued' AND run_at <= now() GROUP BY 1;
```

- **Busy**: running jobs change every few seconds; the queue goes down.
- **Stuck**: the same two rows `running` for far longer than their kind usually takes (an invoice takes well
  under a second; the nightly refresh a few minutes; a dunning run a few minutes), and the queue grows.

`IssueInvoiceJob`s waiting is what customers notice first: submitted orders without an invoice number.

## Restart it

1. Note the stuck jobs (class, arguments, `locked_by`) in the incident channel.
2. Stop the worker (`bin/shiftctl down` stops every process; in production, the worker's service only) and
   start it again.
3. A job left `running` by the stopped worker stays `running`. Queue it again by setting that row's `status`
   back to `queued` and clearing `locked_by` and `locked_at`. Every house job is safe to run twice (invoices
   are numbered when issued, letters are unique per day and stage, balances are rebuilt whole).
4. Watch the queue drain.

## Find the cause

A job that blocks on something outside the database (a file share, an HTTP call) holds a thread for as long
as that takes. Postmortem `2026-09-stuck-worker.md` is the house example. Before queuing a job by hand, check
that the same job is not already `running`.

## Never

Never delete `jobs` rows to "unstick" the worker: the job's work is lost and nothing records it.
