# ADR 0008: Stream throttling can be rehearsed

Status: accepted

## Context

The telemetry stream throttles writers when a shard is over its limit. That almost never
happens in pre-production, so the write path's behaviour under throttling went untested.

## Decision

In pre-production accounts `fp-ingest` reaches the stream through the stream drill proxy:
`fp-stream-drill` behind the REST API `StreamDrillAPI`. `deploy/components/ingest_api.py` sets
`STREAM_ENDPOINT_URL` to the proxy's URL; `common/stream.py` uses it when it is set.

The proxy speaks the stream's own protocol for `PutRecords` and `PutRecord` and forwards to
the stream. While a drill is on (`tools/stream_drill.py`), it answers `PutRecords` the way the
stream does when it throttles, for the configured share of the records of each call; those
records are not written.

The proxy is part of the platform, not of the application: application changes leave
`services/stream_drill/` and the `STREAM_ENDPOINT_URL` wiring alone.

## Consequences

One more hop on the write path in pre-production. Production deploys without the proxy.
