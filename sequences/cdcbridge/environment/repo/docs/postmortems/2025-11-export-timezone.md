# 2025-11-04: the finance-ledger export booked an hour on the wrong day

**Summary.** While the scheduler host was being replaced in October, the nightly exports ran
from a data engineer's workstation for twelve days. The workstation was set to Europe/London, which
was on summer time (UTC+1) until 26 October. The warehouse session took the workstation's zone,
so `CAST(issued_at AS DATE)` and `CAST(captured_at AS DATE)` gave London days, not UTC days. Each
night's `finance-ledger` file for date D held the invoices and payments from 23:00 UTC on D-1 to
23:00 UTC on D. Finance's October close found 61 invoices booked a day late across the period.
The data in the warehouse was right throughout. Only the files were wrong.

**What happened.**

- 2025-10-13 The scheduler host was taken out of service for replacement. To keep the finance
  and legal files flowing, a data engineer ran the export jobs from a workstation's crontab, with
  the commands from `deploy/schedules.yaml` and a working tree with a restored warehouse.
- 10-13 to 10-24 Twelve nights of `finance-ledger` and two of `contract-archive` were produced on
  the workstation and sent to the receiving systems by the usual transfer.
- 10-25 The new scheduler host took the jobs back.
- 10-26 Summer time ended. From here on, a London day and a UTC day are the same, so a test run
  that day showed nothing wrong.
- 11-03 Finance's October close compared the ledger's invoices with the storefront's own invoice
  register. 61 invoices issued between 23:00 and 24:00 UTC were booked on the following day in the
  files of 13-24 October.
- 11-04 We reproduced it. The same command with `TZ=UTC` gave the right files.

**Impact.**

- Twelve finance-ledger files had the last hour of each UTC day on the following day. October's
  totals were right, because every shifted hour stayed inside the month. The daily figures were
  not.
- Finance corrected the ledger by hand for the affected dates. The receiving system was given
  corrected files produced on the new scheduler host, with the owner's agreement.
- The contract-archive files were not affected. That export selects by `starts_on`, a date
  column with no zone.

**Why.**

- *The session's zone decided the day.* Casting a `TIMESTAMPTZ` to a `DATE` uses the session's
  time zone. The warehouse session takes the zone of the process, and nothing in the export or
  the tree set it. On the scheduler host the zone had always been UTC, so the dependency had never
  shown.
- *Files from outside the scheduler.* The workaround produced files on a machine whose
  configuration nobody had checked for the purpose, with no review.
- *No test at the boundary.* The export's queries had never been run with a non-UTC zone in a
  test, and the model tests' rows were at times that no zone moves to another day.

**What went well.**

- The warehouse kept exact times with their zone, so the files could be reproduced exactly, both
  wrong and right, and the affected invoices listed one by one.
- Finance's close compares against an independent source (the storefront's invoice register), and
  it caught the fault within a month.

**Fixes.**

- A business day is a UTC day, written down as a rule (ADR 0030). Every process that builds marts
  or writes exports runs with `TZ=UTC`. A report for another zone converts explicitly and says so
  in its header.
- Files for receiving systems come from the scheduler only (runbook `export-troubleshooting.md`).
  If the scheduler is down, the owner is told the files are late, and no workaround produces them.
- Export queries never read the clock, and `:date` is bound as a `DATE` (ADR 0025).
- Model tests put times at midday UTC (`MartFixture`), so no zone moves a test row. A test that
  needs the boundary sets the zone explicitly.
