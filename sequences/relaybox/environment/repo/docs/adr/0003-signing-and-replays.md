# ADR 0003: Signing, one send path, and replays

Status: accepted (2024-09). Gate: H3-send-path, H3-vectors.

## Decision

- Requests are signed with canonical string v1 (docs/signing.md). `pkg/signing` builds and signs
  it; the customer SDK (`sdk/go/relaysig`) verifies it; both reproduce the shared vectors in
  `sdk/go/relaysig/testdata/vectors.json`, which every change to the format extends.
- **One send path.** Every request to a receiver is built and sent by
  `internal/delivery.Sender`: first sends, retries, the breaker's probes and releases, and
  replays. So every request carries the same headers and the same signature, whatever sent it.
  No other code in `internal/` or `pkg/` makes an HTTP request to a receiver.
- Each endpoint has one signing secret, created with the endpoint and returned once
  (`Endpoints.CreateEndpoint`), sealed at rest (ADR 0008).

## Replays

`Admin.ReplayDelivery` sends a past delivery again, now, for support cases ("we lost it, send it
again"). A replay is exactly what the subscription would send now: the event's body, with the
endpoint's and subscription's current configuration and the current secret, through the `Sender`,
like any send. It is not a copy of the original request. Configuration a subscription or endpoint
gains applies to its replays as to its new deliveries; a delivery the subscription would not send
now is not replayed.

## Consequences

A receiver can verify every request the same way. Changing what is sent means changing the
`Sender`, the loader that gives it the configuration (ADR 0001), and the signing format with its
vectors.
