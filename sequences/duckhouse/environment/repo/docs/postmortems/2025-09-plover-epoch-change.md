# Postmortem: Plover sent ticket event times in milliseconds (2025-09)

## Summary

For three days Plover's `ticket_events` export wrote `occurred_ts` in epoch milliseconds instead of epoch
seconds, without notice. The warehouse read the new values with the clock the source declared (`epoch_s`),
so every event of those days landed tens of thousands of years in the future. Support's first-response
numbers collapsed to zero. Our first fix, shipped before Plover had answered, changed the declaration for the
whole feed and broke every older event instead.

## Impact

- Support's first-response attainment (`mart_support__sla_weekly`, the support operations spreadsheet fed by
  `exports/support_weekly.yml`) showed no ticket answered within target for three days, then, after our first
  fix, none for any week at all, for half a day.
- The board's median hours to first response (`mart_exec__kpi_board`, from `mtr_first_response_hours`) was
  wrong for September until the end of the incident. The board did not meet in that window; nothing wrong
  reached the pack.
- No data was lost: Plover keeps every file, and facts were then rebuilt from every drop each night.

## Timeline (UTC)

| When | What |
|---|---|
| 2025-09-08 01:10 | Plover's export, after an update on their side, writes `occurred_ts` of `ticket_events` in milliseconds. `tickets` is unchanged (`created_ts` still in seconds). |
| 2025-09-08 02:00 | Nightly build passes. Grain, contracts and the support marts' tests all pass. |
| 2025-09-09 08:30 | Support operations asks why yesterday shows no first replies at all. |
| 2025-09-09 10:15 | Cause found: the new values are thirteen digits. A ticket to Plover is opened. |
| 2025-09-09 11:40 | A change declaring `occurred_ts` as `epoch_ms` ships, before Plover answers. |
| 2025-09-09 12:05 | The rebuilt warehouse puts every older event in January 1970; every week's attainment is now zero. |
| 2025-09-09 12:30 | The change is reverted; the three days stay wrong. |
| 2025-09-10 16:00 | Plover answers: the change was not meant to reach exports. They revert it and re-send the three days in seconds. |
| 2025-09-11 02:00 | Nightly build over the re-sent files; numbers right again. |

## What happened

- A clock is declared per column, per source (ADR 0002: `meta.clock` on the column, `dh_clocks` in
  `dbt_project.yml`), and the declaration covers every file the source reads. Plover changed the unit in new
  files only. No single declaration could read both the old and the new files.
- Nothing failed. The values parsed, the grain held, the contracts held. A timestamp around the year 57000 is
  still a timestamp; the support models put the replies after every target, so every ticket missed it.
- The first fix was made from the newest files alone. It was right for them and wrong for every file before
  them, and the build, which rebuilt the fact from every drop, applied it to all of them.

## Why it was not caught

- ADR 0002 says the declarations are learned from the vendor's files and cannot be checked against the data by
  ducklint. Nothing checked that times were plausible: no test bounded an event's time by its drop's day.
- The fix was rehearsed on yesterday's drops only, not on a mirror of all of them
  (docs/runbooks/sandbox-drops.md).

## What went well

- Plover keeps every file; a re-send restored everything.
- Types are ours (ADR 0002): the CSV was read as text, so the change could not silently change a column's type
  as well.

## Actions

| Action | State |
|---|---|
| Revert the declaration change | done, the same day |
| Plover to announce export changes to our vendor contact, with a sample, before they ship | done: agreed with Plover's account team (by email) |
| A rehearsal on a full mirror of the drops for any change to a source's declarations | done: docs/runbooks/vendor-feed-end-to-end.md, "When a vendor changes a feed" |
| A test that an event's time is not after the day its file was dropped | open |

## Lessons

- A vendor changing a format is a question for the vendor before it is a change to us. Patch only once you
  know whether the change is meant, and for which files.
- Every declaration covers every file. Check a change to one against the first file, the newest and the
  ones between.
- "Every test passes" says the models kept their own promises, not that the vendor kept its.
