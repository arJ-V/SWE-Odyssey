# Runbook: seed data

A new account is seeded by the `seed` component (`fp-seeder`), once. `tools/seed.py --force`
writes it again.

- 60 devices, `dev-0001` to `dev-0060`: five of each of the twelve models, ten per site.
  `dev-0001` to `dev-0012` (one of each model) are `active` and have alarms; the others are
  `standby` units.
- Two days of history up to the moment of seeding, one reading per device every five minutes.
- The archive objects those readings would have produced, for all 60 devices: a quarter of an
  hour of arrivals per object. Six devices at `site-01` (`dev-0001` to `dev-0006`) lose their
  uplink for the last half hour of every day and upload ten minutes after midnight.
- Aggregates, kept small so that seeding takes seconds: the pilot devices `dev-0001` and
  `dev-0002` get hourly aggregates for the 48 complete hours before the current hour and minute
  aggregates for the hour in progress; the other active devices get the last complete hour.

The seed writes aggregates and archive objects directly (through `fp-seeder`, which is allowed
to); it does not go through the stream, so seeded devices have no CloudWatch datapoints.
