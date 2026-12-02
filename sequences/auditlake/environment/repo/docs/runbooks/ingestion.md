# Runbook: ingestion

## The two ways in

`audit.emit()` puts an event on `audit-stream` directly. `audit.log()` writes the event as a line
`AUDIT {json}` to the log group `/auditlake/<service>`, stream `audit`; the subscription filter
`to-audit-stream` on each group delivers the group's log events to `al-forwarder`, which puts the
audit lines on the stream. A logged event has no `id` when it is written; the forwarder gives it
one.

Which actions of the sample services use which way is in the docstrings of
`services/svc_*/handler.py`. `tools/emit.py` makes a service perform an action.

## The collector

The event source mapping hands `al-collector` up to 500 records at a time, in stream order, and
waits at most a second to fill a batch. When an invocation fails, the stream gives the same batch
to the function again, up to three more times.

For each batch the collector

1. unpacks the records and tests each event (`common/ingest.py:check`). Refused events are written
   to `quarantine/<shard>-<first sequence number>.jsonl` in the lake bucket, each with `_refused`
   saying why;
2. files the batch under the date of its last record's arrival time;
3. writes one part per tenant and copies it in clear text to the legacy bucket under the same part
   number.

It answers with a summary (`records`, `quarantined`, `parts`) that is also printed to its log.

## Looking at what arrived

```sh
bin/lakectl show-partition --tenant t-acme --dt 2026-03-09
bin/lakectl op stats tenant=t-acme
aws s3 ls s3://al-lake/quarantine/
```

## When events are missing

Check, in this order: the service's own log (did the call fail?), for logged events the
forwarder's log, the collector's log (was the batch processed, was anything quarantined?), and
the partition for the date on which the batch was processed, which is not always the date in the
event.
