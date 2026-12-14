# ADR 0005: The API contract

Status: accepted (2025-02). Gate: H2-proto-compat, H2-gen-stale, H2-rpc-registry, H2-idem-tx,
H2-idem-secret.

## Compatibility

The API (`api/relay/v1`) only grows. A field or enum value is never reused: when one is removed, its
number and its name are reserved (`reserved 9; reserved "old_name";`). A message, service or rpc is
not removed, and a field never changes type. `api/proto.lock` records the API as released;
`relayctl proto-lint` checks the protos against it, and `relayctl proto-lint --update` records a
compatible change. `relayctl gen` regenerates `gen/` (and records what it generated from what in
`api/gen.sum`); generated code is never edited by hand.

## The rpc registry

Every rpc has an entry in `api/rpc_registry.yaml`, keyed `<Service>.<Method>`:

- `scope`: what the caller's key must carry (`api_keys.scopes`). The auth interceptor
  (`internal/auth`) denies an rpc that has no entry at all, and a key without the scope.
- `idempotent`: the rpc is safe to repeat. Callers send `x-relay-request-id`; the idempotency
  interceptor (`internal/idem`) opens the transaction, runs the handler in it and stores the
  response in `idempotency_keys` for 24 hours of platform time; a repeated call with the same key,
  rpc and request id gets the stored response and changes nothing. The handler takes the
  transaction with `store.TxFrom(ctx)` and never begins one of its own, so the response is stored
  only if the handler's writes commit with it. Calls that create things are idempotent.
- `sealed_response`: the stored response is sealed (ADR 0008). Required when the response holds a
  field marked `(relay.v1.secret)`, so a secret never sits in clear in `idempotency_keys`.
  `Endpoints.CreateEndpoint`, which returns the endpoint's secret, is the example.

## Requests

Update rpcs take a field mask (docs/architecture.md, "Updates"). Bad input is reported with field
violations through `pkg/apierr`.

## Consequences

An old client keeps working against a new server. Adding an rpc means a proto change, `relayctl
gen`, a registry entry and a handler.
