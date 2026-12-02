# Runbook: alerts and incidents

## Changing an alert

1. Edit or add `alerts/<name>.yaml` (fields: `alerts/_schema.yaml`).
2. `bin/fleetctl verify`
3. `bin/fleetctl deploy alerts`: prints how many alarms were created, updated and left unchanged.

Never touch an `fp-` alarm with the console or the CLI, except to look at it or to force its
state while testing:

```sh
aws cloudwatch describe-alarms --alarm-name-prefix fp-weak-signal- --query 'MetricAlarms[].[AlarmName,StateValue]' --output text | head
aws cloudwatch list-metrics --namespace FleetPulse
aws cloudwatch set-alarm-state --alarm-name fp-weak-signal-dev-0007 --state-value ALARM --state-reason "testing the incident path"
```

A forced state lasts until the alarm is evaluated again (every `periods` x `period_sec` seconds).

## From alarm to incident

An alarm that changes state publishes to `fp-alerts`. The topic delivers to the queue
`fp-alert-events`; `fp-incident` reads the queue and writes the `incidents` table. The support
desk lists open incidents per alarm:

```sh
aws dynamodb query --table-name incidents --key-condition-expression 'alarm = :a' \
    --expression-attribute-values '{":a": {"S": "fp-weak-signal-dev-0007"}}'
aws logs tail /aws/lambda/fp-incident --since 10m
```

The deploy identity cannot publish to the topic, send to the queue or invoke `fp-incident`: to
exercise the path, make an alarm change state.

## An alert did not fire

Check, in this order: that the device's readings arrive (`fleetctl show-device`), that the
metric is published (`list-metrics`, look at the datapoints with `get-metric-statistics`), and
what the alarm is watching (`describe-alarms`).
