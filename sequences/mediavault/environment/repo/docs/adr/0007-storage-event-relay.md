# ADR 0007: storage events reach the pipeline through a relay

Status: accepted

## Context

The ingest bucket can notify exactly one destination per event type. The probe is not the only
consumer we expect for upload events, and we wanted a queue (with a dead-letter queue) between
storage and the probe.

## Decision

The bucket notifies the function `mv-notify`, which forwards each event to `ingest-queue`.
The relay does not interpret events and does not change their shape: a message on the queue is
`{"Records": [...]}` with the records exactly as the storage service formats them. In
particular the object key in a record is not the key itself but its form-encoded
(`application/x-www-form-urlencoded`) spelling, and the event name says how the object was
created.

The queue format is a contract with every consumer. Consumers adapt to it; the relay is not
changed to suit one of them.

Delivery is at least once, end to end: the same event can arrive on the queue more than once.
