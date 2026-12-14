# Postmortem: both worker threads blocked writing letters (September 2026)

## Summary

On a Monday morning the weekly dunning run (`DunningLettersJob`) wrote its letters to the print directory, a
network share the print vendor collects from. The share's server had stopped answering, and writes to it
blocked without an error. Both of the worker's threads ended up in the same write (the run was queued twice,
once by the scheduler and once by hand when it "seemed slow"), so the worker took no other job: invoices for
submitted orders were not issued for just under two hours.

## Timeline (UTC)

- 06:00 The scheduler queues `DunningLettersJob`; the worker starts it. Letters are created.
- 06:01 `Credit::LetterPrinting` starts writing PDFs to the share; the first write never returns.
- 06:40 Credit control, seeing no letters, queues the run again by hand. The second thread starts it.
- 07:30 The order desk notices that phone orders submitted since six have no invoice number.
- 07:45 `jobs` shows two `DunningLettersJob` rows `running` since 06:00 and 06:40 and a queue of
  `IssueInvoiceJob`s (runbook `worker.md`, "Is the worker stuck?").
- 07:50 The worker is restarted; the share is unmounted; the queue drains in four minutes.
- 08:20 The share is back; `bin/rails credit:print_letters` prints the letters. No letter was sent twice:
  the second run found the week's letters already created (`dunning_letters`' one-a-day index).

## Why

- A job did slow, external I/O on the same two threads that issue invoices.
- The write had no timeout, and nothing alerted on a job running far longer than its kind usually does.
- Queuing a job by hand is easy and nothing said one was already running.

## What went well

- The dunning run itself is idempotent: letters are unique per customer, day and stage.
- Invoice numbering stayed gapless (ADR 0007): numbers are taken when the invoice is issued, not queued.

## Actions

- Letters are rendered into a local directory and the print directory is only named by
  `CRATELINE_PRINT_DIR`; the vendor's copy runs outside the worker (`app/services/credit/letter_printing.rb`).
- Runbook `worker.md`: how to tell a stuck worker from a busy one, and how to restart it safely.
- Operators check `jobs` for an existing run before queuing one by hand (runbook `dunning.md`).

## Lessons

The worker's threads are shared by everything the business needs this hour. A job that talks to the outside
world must be able to fail fast.
