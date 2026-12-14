# 2025-08-19: the bridge host's clock ran seven minutes fast

**Summary.** After the bridge host was rebuilt in July, its time service pointed at servers it
could not reach. Its clock drifted until it was seven minutes fast. Every `_cdc_synced_at` the
bridge wrote in those weeks was up to seven minutes in the future. This had two effects. The
freshness alarm, which compared `_cdc_synced_at` with the monitoring host's clock, could not see
a 25-minute stall on 2025-08-12. And when the clock was corrected on 2025-08-19 it stepped back
seven minutes, so an analyst's incremental extract that selected rows by `_cdc_synced_at` skipped
every row written in the seven minutes after the step. No warehouse data was wrong. One extract
was incomplete for a week.

**What happened.**

- 2025-07-22 The bridge host was rebuilt from the platform image. The image's time configuration
  named the old data centre's servers, which the new network could not reach. The time service
  logged the failure and kept the clock running free.
- 07-22 to 08-19 The clock gained about 15 seconds a day.
- 08-12 02:50 to 03:15 The bridge stalled behind a long transaction at the source (resolved on its
  own at commit). The freshness alarm computed "now minus the newest `_cdc_synced_at`" on the
  monitoring host. With the bridge's stamps about six minutes in the future, the newest row looked
  fresh for the first six minutes of every stall, and the alarm's 20-minute threshold was not
  reached until 03:16, after the stall had ended.
- 08-19 10:05 The platform team found the misconfiguration in a fleet-wide configuration check
  and fixed it. The time service stepped the clock back seven minutes at once.
- 08-19 10:05 to 10:12 The bridge wrote rows with `_cdc_synced_at` values earlier than rows it
  had written in the minutes before the step.
- 08-26 An analyst reported that her weekly support extract was short by about 40 tickets. The
  extract selected `WHERE _cdc_synced_at > :last_run`, and its run at 10:08 on 08-19 had recorded
  a high-water mark seven minutes ahead of rows written after it.

**Impact.**

- No row in `raw` or `hist` was wrong. `_cdc_synced_at` is the bridge's clock by definition
  (conventions), and it recorded that clock faithfully.
- One stall of 25 minutes was not alarmed. It resolved on its own.
- One analyst extract was incomplete for a week and was re-run.

**Why.**

- *A clock compared with another clock.* The freshness alarm subtracted a time stamped on one host
  from the time on another. Any offset between the two hosts became an error in freshness.
- *The bridge's clock used as an order.* The extract used `_cdc_synced_at` as a high-water mark.
  A wall clock can step backwards. The order of changes is the position, `_cdc_lsn` (ADR 0002,
  0019), which never goes backwards for a given row.
- *No alarm on the clock itself.* The time service logged its failure for four weeks, and nobody
  read that log.

**What went well.**

- The warehouse's bookkeeping kept the source's own commit times (`_cdc_commit_ts`) beside the
  bridge's clock. That let us establish exactly which rows were written during the step, and
  confirm that nothing else was affected.

**Fixes.**

- The platform image's time configuration was corrected, and every host now alerts when its
  clock offset exceeds one second or its time service has no reachable server. The time service
  only steps the clock at boot, and slews it afterwards.
- Freshness is computed on one clock: `_cdc_synced_at` against the bridge host's own clock (ADR
  0030, rule 3). Since 2026-10 the metric `cdc_table_last_synced_timestamp_seconds` is compared by
  the scraper on the bridge host (runbook `metrics.md`).
- Incremental readers keep a high-water mark of positions, not of times. The catalog describes
  `_cdc_synced_at` as "when the bridge wrote the row", which is a time on one host's clock and not
  an order.
- We do not publish a latency computed from two hosts' clocks (ADR 0027, 0030).
