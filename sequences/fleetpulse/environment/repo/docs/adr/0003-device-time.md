# ADR 0003: A reading belongs to the time the device took it

Status: accepted

## Context

Devices buffer readings while they have no uplink and send them later, sometimes out of order.
The time a reading reaches the platform says little about when it was taken.

## Decision

- A reading is identified by its device and its device timestamp (`ts`). Wherever readings are
  bucketed (a minute, an hour, a day), the bucket is the one that contains `ts`.
- Readings up to `late_window_sec` old (a setting, see ADR 0004) are accepted and aggregated
  into their own minute. Older readings are still accepted and archived, but they are not
  aggregated: by then the hour has been reported.
- A device clock may run ahead of the platform by at most `max_future_sec`; beyond that the
  reading is rejected.

## Consequences

Aggregates of a recent minute or hour can still change for `late_window_sec` after it ended.
Anything that needs final numbers for an hour waits that long.
