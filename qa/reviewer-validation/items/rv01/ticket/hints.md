# What a teammate would tell you before you start

- In CloudWatch a metric is its name plus its exact set of dimensions. The aggregator publishes
  with one dimension, `Device`; the compiled alarms watch `DeviceId` + `Model`. To CloudWatch
  those are different metrics, so every alarm watches a metric that never gets a datapoint.
  Compare `aws cloudwatch list-metrics --namespace FleetPulse` with
  `aws cloudwatch describe-alarms --alarm-name-prefix fp-`.
- An alarm that gets no data is decided by its missing-data treatment. The compiler sets
  `notBreaching` for every alarm, so "no data" reads as healthy and the alarms sit in OK
  forever. That is right for threshold alerts once the data arrives, and exactly wrong for a
  "device is silent" alert: silence produces no datapoint that could cross a threshold, so that
  rule has to treat missing data as breaching. A rule cannot say so today; the rule fields are in
  `alerts/_schema.yaml` and the compiler is `deploy/alerts_compiler.py`.
- Alarms are evaluated every `periods` x `period_sec` seconds over the last few periods, so with
  10-second periods a state change takes 20 to 40 seconds (a three-period rule about silence
  reacts 50 to 80 seconds after the last datapoint).
- `fp-incident` writes one row per notification under a random id and ignores everything but
  ALARM. Notifications come at least once (SNS, then the queue `fp-alert-events`), and forcing an
  alarm three times sends three. Key the incident on the alarm and the notification's
  `StateChangeTime`, create it conditionally, keep at most one open per alarm, and close on OK.
  Its role policy (`iam/fp-incident.json`) only allows `PutItem` today.
- You cannot publish to `fp-alerts` or invoke `fp-incident` yourself. Exercise the path with
  real readings (`tools/send_readings.py --device dev-0042 --metric battery_pct=3 --count 1`,
  repeated every few seconds), or force a state with `aws cloudwatch set-alarm-state`.
- A new rule means one more alarm per active device, and the seeded devices never report:
  expect twelve open `device-silent` incidents after `bin/fleetctl deploy alerts`.
