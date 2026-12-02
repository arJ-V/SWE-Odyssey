# ADR 0007: The archive is the system of record, laid out by date

Status: accepted

## Context

Aggregates are lossy and minute aggregates expire. Analysts and the compliance export need the
readings themselves, by day.

## Decision

- Every reading that ingest accepts is archived, whether or not it is aggregated.
- The archive is `s3://fp-archive/raw/`, with the date in the key: `raw/YYYY/MM/DD/...`. A job
  that needs a day reads the objects under that day's prefix.
- `fp-archiver` hands readings to the delivery stream `telemetry-archive`, which batches them
  into objects. The delivery stream names an object after the time it writes it:
  `raw/YYYY/MM/DD/HH/telemetry-archive-<time>-<id>`.
- An archived reading is the stream record, unchanged: fields that later become obsolete (a
  retired metric, for example) stay as they were written.
- Nothing rewrites or deletes archive objects except a reviewed maintenance function
  (ADR 0006).

## Consequences

Rebuilding aggregates for a period means reading the objects of the dates it covers.
