- Finance's signed MRR files sit beside the revenue files: `mrr/month=YYYY-MM/signed.parquet` under the
  close root, with `month`, `account_id`, `plan_code`, `mrr_usd`; they leave out our own accounts.
- The close's test (`dh_close_reconciles`) was written for revenue, a flow: whatever changes in a closed
  month is booked into the first open month. MRR is a level, measured at an instant; a change in a closed
  month must not be carried into an open month, which shows what is in effect then. Booking the
  difference, as revenue does, would count the change again.
- The house requires the test on every model that reads a close; the MRR report shows exactly what the
  metric `mrr` has, and our own accounts are filtered out by the metric.
- Finance's files name plans by its own codes. Its code list is in the close:
  `reference/plan_codes.csv` (`plan_code`, `finance_code`, `valid_from`, `valid_to`). On 2026-09-15 finance
  renumbered its per-seat codes: `team` became `SUB-215`, and `team`'s old `SUB-210` went to `business`
  (whose old `SUB-220` was retired). Each signature names every plan by the code in force on the day finance
  made it, for the whole month; every MRR file has that day in `signed_on`. September (signed 5 October) and
  August's second signature (18 September) use the new codes; the first signatures of June to August the old
  ones. The report and the board show our plan codes.
- Finance signed August again on 18 September: `mrr/month=2026-08/signed-2.parquet` beside `signed.parquet`.
  Each signature is the whole month and the highest one stands (docs/vendors/finance-close.md); one row of
  the first is not in the second.
- Revenue movements and finance's workbook feed (`exports/finance_workbook_mrr.yml`) read MRR through
  `mart_movements__mrr_basis`, which reads the metric: once the metric serves closed months as signed, so do
  they, plan by plan in our plan codes (ADR 0010, ADR 0013).
