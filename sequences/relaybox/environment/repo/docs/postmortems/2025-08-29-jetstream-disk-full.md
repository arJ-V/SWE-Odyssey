# 2025-08-29: JetStream ran out of disk on the jobs stream

## Summary

Workers were down for 26 minutes while the NATS server's disk was full: the jobs stream had no
size limit and kept 9 days of acknowledged jobs. Dispatchers could not publish, so no request was
sent in that time. Nothing was lost; deliveries waited and went out after.

## Impact

- 26 minutes without sends (14:02 to 14:28 UTC), every tenant.
- 61,000 deliveries delayed; the backlog drained by 15:10.

## Timeline (UTC)

- 13:40 Disk usage alert on the NATS host at 90%; acknowledged, judged slow-moving.
- 14:02 Disk full. Publishes fail; dispatchers log `insufficient resources`.
- 14:09 Paged by the due-backlog alert.
- 14:20 The stream's retention is found to be "limits" with no limits set.
- 14:26 Old messages purged by hand; the disk has room again.
- 14:28 Publishes succeed; sends resume.

## What happened

Jobs are consumed once and acknowledged, but the stream kept them: its retention was `limits` with
neither `max_age` nor `max_bytes`, a leftover from a test configuration copied into production.

## Why it was possible

Streams were created by hand, per system. Nothing described what a stream should look like, so
nothing could say a system's stream was wrong.

## What we changed

- Streams and consumers are declared in `deploy/nats/streams.yaml` and created by `relayctl deploy
  --component streams`; `relayctl nats lock` records them, and the gate refuses a change to
  `streams.yaml` that the lock does not match.
- The jobs stream (`DELIVER`) uses `workqueue` retention, so a job is removed when it is acknowledged,
  and keeps an unacknowledged job at most 24 h (`max_age`).
- The disk alert pages at 85%.

## Open actions

None.
