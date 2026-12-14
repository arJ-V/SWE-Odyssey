# ADR-0021: Metrics in the embedded metric format

Status: accepted (2025-11)

## Context

Each function wrote counts into its log as prose ("payout run ...: 3 payouts, 1 merchants held").
Nobody could graph them or alarm on them, and a metric API called from a function is one more thing
that can be throttled in the middle of a payout run.

## Decision

- Functions publish metrics as JSON lines in their own log, in CloudWatch's embedded metric format,
  through `common/metrics.py` and nothing else. CloudWatch makes the `Ledgerline` namespace from
  the lines; no AWS call is made to publish.
- Every metric is listed in `metrics.CATALOG` with its unit and meaning. A name that is not listed
  is refused where it is published.
- Dimensions are a closed set of short words (`Schedule`, `Kind`, `Trigger`, `Outcome`, `Rail`), and
  every metric is also published per function alone. Merchants, accounts, payers and references are
  never dimensions or values.
- Metrics count work. Money is never a metric: it is in the ledger and in finance's reports.
- A call site sits in the function's handler, after the work, and names its metrics literally.

## Consequences

Alarms (ADR-0022) can only name catalogued metrics. A question about one merchant is answered from
the run's record and the log line next to the metric, not from metrics. In an account without
CloudWatch the lines are still in the logs (`docs/runbooks/observability-metrics.md`).
