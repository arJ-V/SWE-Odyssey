# ADR 0030: Clocks and business days

Status: accepted (2025-12), amended 2026-10 (metrics)

## Context

Every row in the warehouse carries times from three clocks, and each clock is right about
something different:

| Clock | Columns | Right about |
|---|---|---|
| the shop's application | business columns: `issued_at`, `captured_at`, `opened_at`, `updated_at`, ... | when the business says something happened |
| the source's commit | `_cdc_commit_ts` | when the source committed the change's transaction |
| the bridge's host | `_cdc_synced_at` | when the bridge wrote the row |

The order of changes is none of these. It is the position (`_cdc_lsn`, ADR 0002, 0019).

Two incidents in 2025 came from mixing them up. A freshness alarm compared `_cdc_synced_at` with
the reading host's clock, which was six minutes ahead after an NTP misconfiguration. It paged on
call for a bridge that was fine (postmortem `2025-08-synced-at-clock.md`). Then an export run from
a workstation in British Summer Time put an hour of each night's rows on the wrong day for two
weeks (postmortem `2025-11-export-timezone.md`). In both cases each value was right on its own
terms. The comparison was the mistake.

## Decision

1. **A business day is a UTC day.** Every process that builds marts, writes exports or runs dq
   rules reads the warehouse with the session time zone at UTC, so `CAST(ts AS DATE)` on a
   `TIMESTAMPTZ` gives the UTC day. The bridge host and the scheduler (`deploy/schedules.yaml`,
   cron in UTC) run with `TZ=UTC`. A report for a team in another zone states its zone
   in its header and converts explicitly (`ts AT TIME ZONE 'Europe/London'`). It never relies on
   the session.
2. **Reports book on business columns.** A mart's day comes from the shop's own columns, and its
   header says which one (runbook `add-a-mart.md`, "Which day a row is on"). The bookkeeping
   columns describe the pipeline. A report that books on them reports on the bridge, which only
   data platform's own marts (`table_freshness`, `apply_throughput`) do, and say so.
3. **Freshness is measured on one clock.** How old the newest write is gets computed on the
   bridge host, as `_cdc_synced_at` against that same host's clock (the
   `table_last_synced_timestamp_seconds` metric, compared by a scraper on the same host). It is
   never computed against another host's clock.
4. **No cross-clock latency.** We do not publish `_cdc_synced_at - _cdc_commit_ts` as a latency
   (ADR 0027). It measures the offset between two hosts' clocks as much as it measures the bridge.
   Lag is measured in bytes of WAL.
5. **Reports do not read the clock.** A mart that ages things takes its as-of day from the newest
   row it reads. An export takes its day from `:date` (ADR 0025). Neither uses `now()` or
   `current_date`, so a report rebuilt tomorrow from the same rows gives the same answer.
6. **The bridge's clock is pinned only in tests.** `HouseClock` (`modules/core`) reads
   `-Dcdc.now` or `CDC_NOW` when set. Tests set it. Nothing in a deployed environment does.

## Consequences

- Model tests put their times at midday UTC, so no session zone moves a test row to another day
  (`MartFixture`). A test that needs a boundary sets the session zone explicitly and says why.
- Engineers running exports or marts from a workstation set `TZ=UTC` (runbook
  `export-troubleshooting.md`). Files for receiving systems come from the scheduler only.
- When two reports disagree about a day, check which column each books on before checking the
  data.
