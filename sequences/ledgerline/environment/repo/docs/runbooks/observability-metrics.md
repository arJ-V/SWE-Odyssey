# Metrics

Functions publish metrics as lines in their own log, in CloudWatch's embedded metric format
(`common/metrics.py`, ADR-0021). CloudWatch turns the lines into the `Ledgerline` namespace, each
metric per function (`Function`) and per function and the call's own dimensions (`Schedule`,
`Kind`, `Trigger`, `Outcome`, `Rail`). AWS's own metrics (queues, Lambda errors and throttles)
come from the services themselves.

| Function | Metrics | Dimensions |
|---|---|---|
| `ll-payouts` | `PayoutsSent`, `MerchantsHeld`, `ReturnsResent`, `ReturnsWaiting` (one line per run) | `Schedule`: `weekly`, `daily`, `on_demand` |
| `ll-payout-returns` | `BankFilesRead`, `BankFilesUnused` (one line per file) | `Kind`: `acks`, `returns`, `unknown`; `Rail` |
| `ll-finance-reports` | `ReportsKept`, `ReportsRefused` (one line per report of a nightly run) | `Kind`: the report |
| `ll-risk-rules` | `RiskContractBroken`, `RiskFindings`, `RiskAlertsRaised` (one line per evaluation; dry runs publish nothing) | `Trigger`: `scheduled`, `direct` |
| `ll-webhooks` | `WebhookDeliveries`, `WebhooksDelivered`, `WebhooksRetrying`, `WebhooksFailed`, `WebhooksIncomplete`, `WebhookAttemptsBusy` | `Trigger`: `event`, `retry` |
| `ll-processor-files` | `ProcessorFilesRead`, `ProcessorFilesRefused`, `ProcessorRowProblems`, `ProcessorExceptionsOpened` (one line per file) | `Kind`: `settlement`, `fees`, `disputes` |
| `ll-console` | `ConsoleRequests`, `ConsoleConflicts` (one line per request or job) | `Kind`: `api`, `job`; `Outcome`: `ok`, `refused`, `conflict` |

The catalog in `common/metrics.py` is the list; this table is a summary of it.

## Reading them

With CloudWatch:

```sh
aws cloudwatch get-metric-statistics --namespace Ledgerline --metric-name ReportsRefused \
    --dimensions Name=Function,Value=ll-finance-reports --statistics Sum \
    --start-time 2027-04-12T00:00:00Z --end-time 2027-04-14T00:00:00Z --period 86400
```

Without it (the development emulator), from the log group: every metric line contains `"_aws"`,
and `common/metrics.py` reads lines back (`read_lines`, `sums`).

```sh
aws logs filter-log-events --log-group-name /aws/lambda/ll-webhooks --filter-pattern '"_aws"' \
    --start-time $(( $(date +%s) - 3600 ))000 --query 'events[].message' --output json
```

Log groups keep what the functions wrote for as long as their retention says; metrics read from
logs are as complete as the logs.

## Rules

- A metric counts what a function did, in the unit of the catalog (`Count`, `Milliseconds`).
  Amounts of money are never metrics: they belong to the ledger and finance's reports, which have
  currencies, reconciliation and access control. A metric of money would be a second, unreconciled
  ledger.
- Dimensions are short lower-case words from a closed set (`metrics.DIMENSIONS`). A merchant, an
  account, a payer, a hold, a case or a client reference is never a dimension or a value; the
  function's log line next to the metric names the run, and the run's own record has the detail.
- A function publishes 0 as well as 1: "nothing happened" is a data point, and a graph of a
  scheduled run without its zeros cannot tell a quiet day from a run that did not happen.
- Publishing a metric never calls AWS. A function never waits on, retries or fails because of a
  metric.
- A new metric is a line in `CATALOG` (name, unit, meaning) and a call site that names it literally,
  in the function's own handler, so `tests/observability/test_metric_call_sites.py` can check it.
  A metric nobody publishes is removed from the catalog; an alarm on it would never fire.
- Call sites live in the function's handler module, after the work and outside of it: a metric
  line describes what the answer says, it never decides anything.
