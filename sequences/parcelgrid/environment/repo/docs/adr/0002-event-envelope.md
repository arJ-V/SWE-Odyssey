# ADR 0002: The event envelope and its versions

Status: accepted

## Context

Scanners, the enricher, the projector and the consumers of the status topic are released at
different times. Scanner firmware in particular takes months to roll out, so two generations
of events are always in flight.

## Decision

- Every message between components is an **envelope**:
  `{v, type, parcel_id, occurred_at, source, payload}`. `v` is the envelope version, an integer.
- Each type has a JSON schema per version at `schemas/<type>/v<N>.json`. The current envelope
  version is the highest `N` any type has; every type has a schema for every version up to it.
- A function that consumes envelopes lists the versions it reads in `accepts` in its
  `service.yaml`. `common/envelope.py` refuses any version that is not listed, before the
  function sees the message.
- **A consumer accepts the current version and the one before it.** Producers move first;
  consumers must already understand what they will send.

`gridctl verify` (rule `H2-envelope`) checks the schema directories and every consumer's
`accepts`.

## Consequences

- Introducing envelope version N+1 means a `v<N+1>.json` for every type and `N+1` in every
  consumer's `accepts`, and each consumer's code has to handle what changed.
- Dropping version N-1 from a consumer is only possible once version N+1 exists.
- Schemas are validated by `common/schema.py`, which implements the keywords we use and refuses
  the rest.
