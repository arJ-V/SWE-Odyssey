# Event contracts

One file per event type and version: `<DetailType>.v<N>.json`, a JSON Schema for the event's
`detail`, carrying `"x-detail-type"` and `"x-version"` and requiring `schema_version` with
`"const": <N>`.

The pricing service publishes no events yet. The conventions and the publisher
(`common/events.py`) are in place so that the first event does not have to invent them; see
`docs/adr/0007-event-contracts.md`.
