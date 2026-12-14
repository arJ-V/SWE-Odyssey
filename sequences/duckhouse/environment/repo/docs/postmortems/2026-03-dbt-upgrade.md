# Postmortem: the toolchain upgraded under a running nightly (2026-03)

## Summary

dbt, its DuckDB adapter and DuckDB itself were upgraded in place in the warehouse's toolchain
(`/opt/dh-venv`) while the nightly run was using it. The run died halfway with an import error, leaving the
warehouse half last night's and half the night before's. The re-run on the new toolchain passed every test,
and still changed a number the support spreadsheet keys on, because one model relied on an order dbt and
DuckDB never promised.

## Impact

- From 02:20 to 09:40 UTC every dashboard read a mix of two nights: the models built before the crash had
  the new day, the rest did not. Nobody was told which was which.
- For two days after, a support model's list of agents per ticket came out in a different order than
  before. The support operations spreadsheet matched rows on that text and counted 140 tickets as changed
  that had not changed.
- No data was lost, and no closed number moved.

## Timeline (UTC)

| When | What |
|---|---|
| 2026-03-10 02:00 | Nightly run starts on the old toolchain. |
| 2026-03-10 02:15 | A scheduled host maintenance job upgrades the toolchain's packages in place (`pip install --upgrade` of the pinned set, new pins). |
| 2026-03-10 02:20 | The nightly run's next model fails: the adapter now loaded does not match the dbt core already in memory. The run exits. |
| 2026-03-10 08:30 | Finance asks why revenue has today's invoices but the board's ticket counts do not. |
| 2026-03-10 09:40 | Nightly re-run by hand, on the new toolchain. Every test passes. |
| 2026-03-11 10:00 | Support operations reports 140 tickets "changed" that nobody touched. |
| 2026-03-11 14:00 | Cause found: a list column built with `string_agg` and no `order by` came out in a new order. |
| 2026-03-12 | The model orders its list; the spreadsheet's next import is clean. |

## What happened

- **In-place upgrades are not atomic.** A Python environment upgraded package by package is, for a while,
  neither the old set nor the new. A long-running process that imports modules lazily (dbt does, per
  command and per adapter) can load half of each. The nightly run was such a process.
- **A failed build leaves what it finished.** Each model's table is replaced in its own transaction, so a
  build that stops after half its models leaves those models new and the rest old. Nothing about the
  warehouse said it was mixed.
- **Unordered aggregates are unordered.** `string_agg(x, ', ')` gives the items in whatever order the engine
  reads them, which depends on threads, on the physical layout of the input and on the engine's version. The
  old version had happened to give the same order every night for a year. The new one gave another, also
  stable, also unpromised. Both passed every test, because no test can assert an order nothing guarantees.

## Why it was not caught

- The upgrade was host maintenance, not a change to the warehouse: it was not rehearsed, not reviewed by the
  team, and not timed against the nightly window.
- The run's failure was in the scheduler's log only. There was no record in the warehouse of a run that
  had started and not finished.
- The export's text column was not part of any contract: the spreadsheet read it, but nothing told us the
  spreadsheet keyed on it.

## What went well

- Every test passed on the re-run, and every number that had a test was the same before and after the
  upgrade. The house's grain and contract tests (ADR 0003) were the reason we trusted the new toolchain within
  the hour.
- The close was not affected: closed months are served from finance's files (ADR 0005), whatever the engine.

## Actions

| Action | State |
|---|---|
| The toolchain is one directory, built beside the old one and switched in one step, never upgraded in place; the launchers name it (`bin/dh`, `bin/ducklint`: `#!/opt/dh-venv/bin/python3`) | done |
| A toolchain change is a change to the warehouse: rehearsed with `bin/dh dev-warehouse` and a deploy on a copy of production, and `bin/dh diff` of every exported relation old against new | done: docs/runbooks/releases.md (rehearsing), docs/runbooks/cost.md (measuring) |
| No upgrade inside the nightly window | done: host maintenance runs after the business day starts |
| Every list column orders its items (`string_agg(x, ', ' order by x)`) | done: no unordered list remains in `models/` |
| Every run is recorded where the warehouse can show it, including the ones that never finish | done in May 2026: `ops.runs`, `bin/dh status`, `bin/dh runs` |
| Exports list their columns and types, and their readers' keys | done in September 2026: ADR 0013 |

## Lessons

- The toolchain is part of the warehouse. Change it the way you change a model: rehearsed, reviewed, and
  shipped at a time you chose.
- A failed run leaves a mixed warehouse. Until a run has finished, the numbers are not "last night's".
- If a reader can see an order, the order is part of the output: write it down in the SQL.
