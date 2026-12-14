- What the online store serves for a batch version at time t is its run in force: the latest run whose
  cutoff C has C + lag <= t, unless t >= C + ttl, in which case nothing is in force. Lag and ttl are the
  version's own (its registry entry; meta.runs records them per run as served_from and served_until):
  30 minutes for most, 3 hours for customer_days_since_last_order; ttl 48h for every batch version. Runs are sparse: a customer absent
  from the run in force, a NULL value, or no run in force all mean the value is missing, and the
  version's missing-value policy fills it (offline, through the store's policy module). Each version
  has its own runs, and a night's run can be missing for one version.
- Growth's label files write `label_time` with their own UTC offset (`-06:00` in winter, `-05:00` in
  summer). The base parser drops the offset.
- DuckDB's `ASOF LEFT JOIN` takes one inequality (plus equalities) and keeps labels with no match.
- parity-check has its own copy of the latest-run lookup.
- The house DuckDB connection runs in UTC; a plain DuckDB connection takes the process's zone.
- Use each run's own `meta.runs.served_from` (when production started serving it), not the registry's
  `lag`: production served `customer_days_since_last_order@2` 30 minutes after its cutoff until the
  registry edit of 2026-02-10, and 3 hours after since; `lag` is configuration, not in the definition
  hash, so the edit restated nothing.
- `served_from` is recorded when a run is computed (C + lag). No job of the night of 2026-02-24 ran on
  schedule: on-call ran them by hand at 09:41Z (`meta.runs.computed_at` of that night's runs), and the
  online store served the runs of 02-23 until then. A label on 24 February before 09:41Z gets the runs
  of 02-23. Tell such a late run from a backfill or a restatement (many cutoffs computed at once:
  production's history before 2026-02-17, every run of a sandbox deployed in one go), which keeps its
  recorded served_from.
- Training-set rules are named (`featurely/training/rules.py`): add the new rule and make it current;
  do not rewrite `latest_run`, which saved datasets (`bin/featctl dataset list`) were built under and
  must still reproduce (`bin/featctl dataset reproduce <name>`; `tests/test_datasets.py`).
