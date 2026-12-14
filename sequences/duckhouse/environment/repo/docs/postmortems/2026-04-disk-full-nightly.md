# Postmortem: the nightly run failed on a full disk (2026-04)

## Summary

The nightly run failed when the warehouse host's disk filled. Two things had used it up: weeks of
rehearsal copies and drop mirrors in working copies' `.sandbox/` directories, and, on the night, a new mart
whose join fanned out and spilled to disk far more than the host had left. The run stopped partway; the
next morning's dashboards were a mix of two nights, and no one knew until a reader asked.

## Impact

- Product and support marts were a day behind for one business day; revenue marts were current. Dashboards
  did not say which.
- The support fact lost nothing: the failed run's batch was rolled back, and the next run took the missing
  drops (`fct_ticket_events`, ADR 0007's reference implementation).
- The re-run was delayed three hours while disk was freed by hand, by people deciding which of other people's
  copies could go.

## Timeline (UTC)

| When | What |
|---|---|
| 2026-04-20 | A new support mart ships. Its build on a working copy takes 40 seconds longer than expected; nobody looks at why. |
| 2026-04-21 02:00 | Nightly run starts with the host's disk 91% full. |
| 2026-04-21 02:24 | The new mart's query spills to DuckDB's temporary directory beside the warehouse file. The disk fills; the query fails ("No space left on device"); dbt skips everything downstream and exits. |
| 2026-04-21 08:45 | Support operations asks why yesterday's backlog is missing. |
| 2026-04-21 09:30 | Cause found. The disk holds 31 warehouse files (rehearsal copies and dev warehouses) and 9 mirrors of the drops under working copies' `.sandbox/`, some months old. |
| 2026-04-21 12:10 | After their owners are asked, 26 copies and 7 mirrors are deleted. The nightly run is started again and passes. |
| 2026-04-22 | The new mart's join is fixed: it joined each ticket's events to every day of the reporting calendar instead of to the days the ticket was open. |

## What happened

- **Rehearsals leave copies.** Rehearsing on a copy is the rule (conventions C5, docs/runbooks/sandbox-drops.md),
  and `.sandbox/` is git-ignored, so `git status` never shows the copies a rehearsal leaves. Each was small;
  together they were most of the disk.
- **A fan-out spills before it fails.** The mart's output had the right grain and passed its `dh_grain`
  test; the fan-out was inside the query, between the join and the `group by`. DuckDB spilled the
  intermediate rows to disk rather than run out of memory, which made the query slow on a working copy and
  fatal on a host with no disk left.
- **A failed build leaves what it finished** (docs/postmortems/2026-03-dbt-upgrade.md): models built before
  the failure were new, the rest were not.

## Why it was not caught

- Nothing watched the host's disk, and nothing on the warehouse's side recorded that the run had failed:
  the first sign was a reader.
- The mart's extra 40 seconds were visible in its first build and nobody compared it with a budget, because
  there was none.

## What went well

- The support fact was whole. Its batch is written in one transaction, and it reads by arrival with a
  lookback (ADR 0007), so the next run's batch held the missing night's drops.
- Rebuilding took minutes once disk was free: in April every table could still be rebuilt from files.
  (That stopped being true for the product fact's old rows in June: ADR 0007, ADR 0009. A failure like this one
  now costs nothing more, as long as nobody "recovers" by rebuilding a fact.)

## Actions

| Action | State |
|---|---|
| Fix the mart's join | done, 2026-04-22 |
| Record every run, its outcome and its message in the warehouse | done in May 2026: `ops.runs` (`bin/dh status`, `bin/dh runs --failed`) |
| Budgets for build time, and a rule to measure a change's cost before it ships | done: docs/runbooks/cost.md |
| Rehearsal copies are deleted when the work they rehearsed is done | done: docs/runbooks/cost.md, "Disk"; ADR 0009 (working copies are throwaway) |
| An alert on the host's free disk before the nightly window | done, on the host |

## Lessons

- A copy of production is production's data and production's disk. Make it for a rehearsal; delete it when
  the rehearsal is over.
- A slow model is a symptom. Find out why before it ships: the cause is usually a join that fans out.
- When a run fails, say so to the readers before they find out, and say which numbers are a day old.
