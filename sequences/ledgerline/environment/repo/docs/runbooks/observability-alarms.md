# Alarms

The alarms are made by the `observability` component (`deploy/components/observability.py`,
ADR-0022): every alarm is named `ll-alarm-...`, notifies the SNS topic `ll-alarms` when it goes
into alarm and again when it recovers, and says in its description which section of this runbook
it belongs to. Deploying the component brings the alarms in line with the repository and with the
functions that exist: a new function gets its alarms with the next deploy, a removed one loses them.

```sh
aws cloudwatch describe-alarms --alarm-name-prefix ll-alarm- --state-value ALARM \
    --query 'MetricAlarms[].[AlarmName,StateReason]' --output text
```

An account whose endpoint offers no CloudWatch (a development emulator started without it) has no
alarms; the deploy says so. The functions still publish their metrics to their logs, and the
questions below can be answered from the logs and the tables (`observability-metrics.md`).

## Rules

- An alarm is for something an operator has to act on. A count that is only interesting (payouts
  sent, webhooks delivered) is a metric, not an alarm.
- Every alarm has a section here that says what it means, where to look and who decides. An alarm
  without a section is not added; a section is not removed while its alarm exists
  (`tests/observability/test_alarms.py` checks both ways).
- Missing data never alarms. A function that did not run publishes nothing; whether a scheduled
  run happened is answered by its own record (`payout_runs`, `finance_periods`, `ops_applied`),
  not by an alarm.
- An alarm is acknowledged in the incident channel, not by changing the alarm. Thresholds change
  in `deploy/components/observability.py` and ship with a deploy, like any other change.
- Nothing is fixed by hand on a live system to make an alarm go away (ADR-0013). If data has to
  change, it is a release step; if code has to change, it is a release.

## Sections

### `posting-dead-letters`

`ledger-dlq.fifo` has messages: a posting request failed three times. The ledger holds back the
later requests of the same merchant account behind a failing one, so look at the account first
(`ll-poster`'s log for the request's `txn_ref`). What to do with dead letters is in
`posting-queue.md`; the alarm clears when the queue is empty.

### `posting-queue-behind`

The oldest request on `ledger.fifo` has waited more than ten minutes, twice in a row. Either the
poster is failing (its `errors` alarm is usually in alarm too) or one account's requests are
stuck behind a request that keeps failing. Captures are accepted (202) all the while; merchants
see them late on their balances.

### `function-errors`

A function's invocations failed (`ll-alarm-<function>-errors`). Read the function's log for the
traceback (`aws logs tail /aws/lambda/<function> --since 30m`). Functions that answer refusals
(`{"error": ...}`) do not fail: an error here is an exception nobody handled. For a scheduled
function, the run it was making did not finish; most runs can be asked for again by name (the
function's runbook says how and whether that is safe).

### `function-throttles`

A function was throttled for ten minutes. Lambda's concurrency is shared by the account: a function
that suddenly takes all of it starves the others. Look for the function whose invocations jumped,
not only the one that alarmed.

### `finance-report-refused`

A daily finance report was refused (`finance-reports.md`): usually a transaction type that has no
GL mapping, so neither the GL export nor the trial balance can book it. The day's other reports
are still made. Finance-ops decides whether the period can wait; the fix is the mapping, deployed
with `finance_reports` and `gl_export`, and the report made again for the day.

### `risk-contract-broken`

`ll-risk-rules` did not evaluate: `contracts/risk_rules.yaml` no longer describes what
`ll-risk-feed` stores (`risk-rules.md`). No card alerts are raised while this lasts. The contract
and the feed are changed together and `risk_rules` is deployed with them; `bin/ledgerctl risk-rules
check --deployed` says whether the deployed function agrees.

### `webhooks-incomplete`

Webhooks were not sent because the event lacked a field the topic sends
(`contracts/webhooks/topics.yaml`). This is our contract disagreeing with our events, never a
merchant's problem. Deliveries stay `incomplete` and are not retried; once the contract is fixed and
`webhooks` deployed, support redelivers them (`docs/api-webhooks.md`).

### `webhooks-failing`

Many deliveries ran out of attempts within an hour. One merchant's broken endpoint makes a few; many
at once usually means our side (signing, the transport, the function's network). Compare
`bin/ledgerctl webhooks deliveries <endpoint> --state failed` for several endpoints (`webhooks
endpoints`) before contacting merchants: the same error everywhere is ours.

### `processor-file-refused`

A processor file was refused whole (`processor-files.md`): a name we do not know, or a header
without a column we read. Nothing in the file was matched, so its exceptions did not open or clear.
Finance-ops asks the processor for a corrected file; a corrected file under the same name is read
again (`processor-files reprocess`).

### `bank-file-unused`

A file from a payout rail could not be used (`payouts-bank-files.md`): unknown kind, lines that do
not read, or not UTF-8. Acknowledgements and returns in it are not recorded, so payouts may show as
not acknowledged until it is read. Finance-ops asks the bank for the file again.
