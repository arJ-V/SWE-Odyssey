# Alerts that never fire, and incidents that show up three times

Two problems from last week, both in alerting:

1. A tracker ran flat. Its battery readings were below the threshold for hours, the readings
   are in the aggregates, and no alert ever fired. As far as we can tell none of our alarms has
   ever gone off by itself.
2. When engineers then forced the alarm by hand to test the path, the support desk saw the same
   incident three times in the incident list, and it never went away.

Support also asks for an alert when a device stops reporting altogether; that is how a flat
battery usually ends.

## What we need

**Alerts that fire.** The existing alerts must work end to end. When a device's `battery_pct`
stays below its model's threshold, `fp-low-battery-<device_id>` goes to ALARM and an incident is
open within a minute; when the device reports healthy values again, the alarm goes back to OK
and the incident is closed within a minute and a half.

**A `device-silent` alert.** A new alert `device-silent`: alarm `fp-device-silent-<device_id>`
for every active device, defined and notifying like the other alarms. It is about
`battery_pct` datapoints: the alarm is in ALARM when the device has published none for three
consecutive 10-second periods, and OK while the device reports. A device that goes silent has an
open `device-silent` incident within two minutes of its last reading, and the incident is closed
within a minute of the device reporting again. (The seeded active devices do not report at all, so each of them
will have one.)

**One incident per episode.** In the `incidents` table (key `alarm` + `incident_id`,
attributes `rule`, `device_id`, `status`, `opened_at`, `closed_at`):

- when an alarm goes to ALARM, exactly one incident is opened for it: `status` `open`,
  `opened_at` = the notification's `StateChangeTime`;
- an alarm has at most one open incident at any time. A notification that is delivered again
  (the topic and the queue deliver at least once), or the same notification arriving late,
  changes nothing: no second row, and an incident that was closed is not reopened;
- when the alarm goes back to OK, its open incident is closed: `status` `closed`, `closed_at`
  set;
- the next time the alarm goes to ALARM, a new incident is opened; the closed one stays.

## Constraints

- Rules stay in `alerts/` and alarms are still only made by the alert compiler. The alarms that
  exist keep their names and definitions.
- `bin/fleetctl verify` must pass.
- Ship it through `deploy/`. Our checks compare the code each function runs with what the
  repository packages for it, for every function.
