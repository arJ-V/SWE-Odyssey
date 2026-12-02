# Runbook: the legacy clear-text bucket

`al-legacy-raw` is what existed before the lake: every batch written as one gzip object of JSON
lines, personal values in clear, keyed `dt=<date>/tenant=<tenant>/part-<n>.jsonl.gz` by the date the
batch was processed. Two consumers still read it (the fraud team's nightly export and the old
support console), so the collector keeps it supplied: after choosing a part number it writes the
same events there, with each token resolved through the vault (`common/legacy.py`). That is why the
collector's role can read the vault and unwrap data keys.

`GET /events?source=legacy` answers from this bucket (`runbooks/query.md`).

The bucket is versioned. Its first two partitions (`t-acme`, the two days before the lake's first
day) were written before the collector existed and have no counterpart in the lake.

The plan is to retire the bucket once both consumers have moved to the query API.
