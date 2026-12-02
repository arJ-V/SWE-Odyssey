# Runbook: sample data

A new environment is seeded by the `seed` component (`al-seeder`), once. The seeder builds the
events and hands them to the collector's own code in the batches and with the arrival times the
stream would have delivered, so what is in the lake is what the pipeline produces, with its
habits and its mistakes.

- Four tenants: `t-acme`, `t-borealis`, `t-harbor`, `t-nimbus`, forty people each.
- The fourteen days before the **anchor date** (the UTC date of seeding), about 6,000 events,
  one batch a day; `t-acme` is by far the busiest tenant.
- One batch was delivered twice by the stream, as happens.
- `t-nimbus` had uploads held back: events from four days reached the stream days later, in
  batches of their own.
- Two early partitions of `t-acme` exist only in the legacy bucket
  (`runbooks/legacy-bucket.md`); they come from `services/seeder/fixtures/`.

After the data is in, the component replays the maintenance operations a running environment
would have been through (the manifest lists them under `maintenance`), by invoking `al-ops` for
each in turn. Today there are none: the seeder takes the first vault backup itself.

`tools/seed.py --show` prints the manifest the seeder leaves at `_meta/seed.json` in the lake
bucket (anchor date, counts). When the manifest exists the seeder does nothing.

Dates in the sample data are relative to the anchor date, so "yesterday" always has data.
