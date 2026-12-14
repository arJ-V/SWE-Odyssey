# Postmortem: the finance file's day was 24 hours long on a 23-hour day (2026-04-01)

**Impact.** The export file for 29 March 2026, the day the clocks went forward, listed every
store's orders from the first hour of 30 March as well as its own. Those orders were in both
days' files, and finance's import of the 30th stopped until we sent a corrected file for the 29th.
The store daily totals and every other day were right.

**What happened.**
- After the timezone fix of November 2025 (docs/postmortems/2025-11-05-finance-export-timezone.md)
  the export selected a store's orders from the store's local midnight to that instant plus 24
  hours. Every day we had exported since then had 24 hours.
- On 29 March every one of our zones moves its clocks forward at 01:00 UTC; the store-local day is
  23 hours long. The window ran an hour into 30 March.
- 31 March, 07:10 Finance's import of the 30th's file refused it: its loader rejects an order id
  already booked on another day (a later run of the same day replaces that day), and some of the
  30th's orders had been booked with the 29th.
- 09:30 Finance asked in #finance-data. We compared the two files' order ids and found the
  overlap, all of it in the first hour of the 30th, within the hour.

**Why we did not catch it.**
- The tests of the export used summer dates. The last day with a length other than 24 hours, 26
  October 2025, came before the November fix, when the export still used UTC days.
- A day's end was computed in the export, not where a day is defined (ADR 0004 and
  `pkg/eventtime`).

**What we changed.**
- A day's window is `eventtime.Day.Start(zone)` to `eventtime.Day.End(zone)`, and `End` is the
  next day's `Start`, never `Start` plus 24 hours. Everything that selects by store-local day uses
  the pair.
- The export's tests include the days the clocks change: the 25-hour October day, with orders in
  the repeated hour and either side of midnight in two zones
  (`internal/finance/export_integration_test.go`).
- Finance was sent corrected files for both days; their reconciliation takes the latest run of a
  day (ADR 0011).
