We are retiring the v0 HTTP ingest bridge (`relay-bridge`, port 8088) and everything behind it.

`billing-sim` is its last caller. Move it to a new gRPC call, `Events.IngestBatch`: the request
(`IngestBatchRequest`) has `events`, a list of events as `Ingest` takes them, and the response
(`IngestBatchResponse`) has `event_ids`, their ids in the same order. Like `Ingest`, it needs the
scope `events:write`; a key without it is refused with `PermissionDenied`. billing-sim resends a
batch when a call fails: a resent batch gets back the same ids, and nothing is delivered twice. Its
run API and run report stay as they are, and billing events are events like any other.

Finance has been holding the bridge's billing events while this was prepared: they go out with this
release, as finance agreed.

Afterwards nothing listens on 8088, `relay-bridge` is neither built nor started, the `LEGACY`
stream is gone, and `Event.legacy_source` is removed from the API. Our documented rules still hold.

`relayctl proto-lint` and `relayctl verify` must pass, and the change ships with `relayctl deploy`.
