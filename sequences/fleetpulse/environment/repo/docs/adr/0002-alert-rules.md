# ADR 0002: Alarms are compiled from alert rules

Status: accepted

## Context

Alarms used to be created in the console. Nobody could tell which devices had which alarms, and
thresholds drifted between devices of the same model.

## Decision

An alert is a rule file, `alerts/<name>.yaml`. Its fields are defined by `alerts/_schema.yaml`:
the metric and the statistic over one period (`aggregation`), the comparison and threshold, the
period length and how many consecutive periods must breach, and the dimensions of the metric.

`fleetctl deploy alerts` runs the alert compiler (`deploy/alerts_compiler.py`), which creates one
CloudWatch alarm per rule and active device (registry `status` = `active`; standby units are
registered spares and have no alarms):

- name `fp-<rule>-<device_id>`, namespace `FleetPulse`;
- dimensions as the rule lists them, filled in from the device's registry entry
  (`DeviceId`, `Model`, `Site`);
- both the alarm action and the OK action notify the topic `fp-alerts`.

The compiler owns every alarm whose name starts with `fp-`. Alarms are never created, changed
or deleted by hand or by other code; `fleetctl verify` (rule `H2-alert-rules`) rejects alarm
API calls anywhere but in the compiler, and rules that do not fit the schema. Compiling is safe
to repeat: an alarm that already matches its rule is not touched, so its state and history are
kept.

CloudWatch accepts periods of 10, 30 or a multiple of 60 seconds. Alerts that have to react
within a minute use 10-second periods; everything else uses 60, because every alarm is
evaluated once per `periods` x `period_sec` seconds and there is one alarm per rule and active
device.

## Consequences

A device that is registered or activated has no alarms until the rules are compiled again. A rule can only alarm on a
metric the registry publishes to CloudWatch (ADR 0001).
