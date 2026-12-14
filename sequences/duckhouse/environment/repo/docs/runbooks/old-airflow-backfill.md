# Runbook: backfilling the board rollup (Airflow)

How the board's revenue rollup was backfilled when it ran on Airflow.

1. In the Airflow UI, pause `board_rollup_daily`.
2. Clear the task instances of `build_legacy_rollup` for the months to backfill (Browse > Task
   Instances, filter by execution date).
3. Trigger `board_rollup_backfill` with `{"start_month": "YYYY-MM", "end_month": "YYYY-MM"}`.
4. When it finishes, unpause `board_rollup_daily`.

The rollup reads Tallybird's files directly and groups by the month of issue as Tallybird writes it.
Credits are taken from every credit note that is not voided.
