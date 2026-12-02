# ADR-0003: Idempotency

Status: accepted

## Context

Merchants' clients retry. A request that timed out on their side may well have reached us, and
the retry must not move money a second time.

## Decision

- A request's identity is `{merchant_id}:{client_ref}`. Two requests with the same identity are
  the same request, whenever they arrive.
- The first posting of a request writes that key to the `idempotency` table with a conditional
  put, together with the request and the result of posting it. A repeat finds the key and
  returns the stored result; it posts nothing.
- The deduplication id of the message on `ledger.fifo` is derived from the same key, so that
  the queue drops what it can before the poster sees it.

## Consequences

`client_ref` is required on every request that moves money. Anything that puts a posting request
on the queue (the API, tools) must keep the request's identity intact.
