# Runbook: finance re-export

Finance takes the latest export run of a day (ADR 0011). When a day's figures change (a late fix,
a repair), run the day's export again:

- by hand on a workstation, for a check: `bin/streamctl finance export --day 2006-01-02` writes a
  file under `var/exports/` and a `finance_export_runs` row;
- in the deployed environment: as an ops step of the release that changed the figures, so the
  export runs after the change, once.

Tell #finance-data which days were re-exported and why.
