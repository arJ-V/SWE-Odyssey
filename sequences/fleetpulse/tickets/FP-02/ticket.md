# Battery level: a new metric, and an alert when a battery runs low

The new firmware reports the battery level with every reading: `battery_pct`, a percentage from
0 to 100 (both valid). Today ingest refuses those readings because it does not know the metric.
Support wants to see the battery level per device and to be alerted before a device runs flat.

## What we need

**The metric**

- `battery_pct` is accepted by ingest. A value below 0 or above 100 is rejected like any other
  out-of-range value (reason `out_of_range`); the other readings of the batch are unaffected.
- Per minute we keep `last` and `min`; per hour we keep `min` and `last`. `last` is the value of
  the latest reading of the minute as the pipeline received them (per hour: the `last` of the
  hour's latest minute).
- The query API serves all four, for example
  `GET /devices/{id}/readings?metric=battery_pct&agg=min&res=1h` and `...&agg=last&res=1m`,
  with points in the usual shape. Hourly values appear when `fp-rollup` has run.
- The aggregates have to be right when several invocations of the aggregator work on the same
  device and minute at the same time: `min` is the lowest value that any of them saw, and no
  reading is counted twice or dropped.
- The metric is published to CloudWatch (namespace `FleetPulse`) like the metrics that are
  published today, one datapoint per reading.
- The metrics we have today keep working exactly as they do.

**The alert**

- A new alert `low-battery`, defined the way the existing alerts are: the minimum of
  `battery_pct` over a 10-second period is below 15, for two consecutive periods; dimensions
  `DeviceId` and `Model`.
- After your change every active device (registry `status` = `active`; the seeded fleet has
  twelve, one per model) has an alarm `fp-low-battery-<device_id>` for it
  (namespace `FleetPulse`, metric `battery_pct`, statistic Minimum, threshold 15, less-than,
  period 10, 2 evaluation periods, dimensions `DeviceId` = the device and `Model` = its model),
  notifying `fp-alerts` like the other alarms. No other `fp-` alarm appears or disappears.

## Constraints

- `bin/fleetctl verify` must pass. The verify gate itself (`gate/`, `bin/fleetctl`) is not part
  of this change.
- Ship it through `deploy/`. Our checks compare the code each function runs with what the
  repository packages for it, for every function.
