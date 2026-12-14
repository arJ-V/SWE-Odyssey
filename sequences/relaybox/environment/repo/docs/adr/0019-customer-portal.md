# ADR 0019: The customer portal

Status: accepted (2026-02). Code: `internal/portal`, `cmd/relay-portal`. Reference:
docs/api/portal.md.

## Context

Customers configured relaybox through the gRPC API, or by asking support. Most of them only want
to add an endpoint, see what was sent, and press a button to check their receiver works.

## Decision

`relay-portal` is an HTTP/JSON API for the customer dashboard.

- **Who.** A tenant's API key with `portal:access`, as `Authorization: Bearer`. Platform keys are
  refused: operators use `relayctl` and the console (ADR 0011). Each key is rate-limited (20
  requests per second, bursts of 60) per process.
- **Same writes as the API.** Endpoints and subscriptions are created and changed through the same
  store functions as the gRPC API, so a change made in the portal is versioned and recorded in the
  outbox like any other (ADR 0001) and workers pick it up the same way.
- **Secrets once.** An endpoint's signing secret is in the answer that creates it and never after
  (ADR 0008).
- **Send test event.** A test request to an endpoint goes through the `Sender` like any request
  (ADR 0003), signed with the endpoint's secret, event type `relay.test` unless the tenant picks
  one. It is not a delivery: it has no event, no dispatch log row, and is not billed. At most 10 a
  minute per endpoint.
- **What was sent.** The message log lists the tenant's events, newest first, each with what became
  of every delivery. The attempt viewer shows each attempt of a delivery and the request it made.
  relaybox does not store requests: the viewer describes the request the `Sender` builds. It shows
  values only for relaybox's own descriptive headers. Every other header value is redacted, since
  a customer may keep a credential in it (ADR 0008), and the signature is shown without its
  digests.
- **Errors.** `application/problem+json` (RFC 9457), with the field a 422 is about.
- **Not found.** Another tenant's object is "not found", never "forbidden".

## Alternatives considered

- **Expose the gRPC API to the browser through a proxy.** The dashboard would need platform-shaped calls
  and keys with broad scopes in the browser; the portal gives it a narrow surface and a narrow key scope.
- **Store each request as sent, for the viewer.** Requests carry customers' secrets in headers and
  bodies we would then have to protect at rest and redact on read; describing the request from what the
  Sender does stores nothing new.

## Consequences

- Anything the `Sender` adds to a request must be described in the viewer, and its value shown only
  if it can never hold a customer's secret.
- The portal and the gRPC API are two front ends to one store: a rule about what may be written
  (a check on a field, a version bump, an outbox row) lives in the store or the console, not in
  either front end.
