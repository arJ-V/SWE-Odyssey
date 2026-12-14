# Changelog: ledgerline_client

## 1.3.0

- `PortalClient` for MerchantAPI: `accounts`, `balance`, `transactions`, `statement`, and the
  lists `payouts`, `refunds`, `disputes`, `statements` with their `iter_*` walkers (`Page`,
  `iterate`).
- `webhooks`: `verify`, `construct_event`, `parse_header`, `sign`, `signature_header`,
  `SignatureError`.
- `Client.refund(capture_ref, amount, client_ref=...)`: `POST /refunds`, retried like captures.
- Retries also on 429, and a `Retry-After` the API sends is honoured (up to `max_wait`, 30 s).
- `ApiError.code` (the answer's `error`) and `ApiError.retryable`.
- `new_client_ref(prefix)`; `Client.attempts` counts the HTTP requests sent, retries included.

## 1.2.0

- `capture(..., processor_ref=...)`: the processor's charge id, so the ledger can match the
  processor's settlement report to the capture (docs/adr/0017-processor-integration.md).

## 1.1.0

- Retries keep the request's body, `client_ref` included. 1.0 made a new `client_ref` for each
  attempt, so a retry after a lost answer was a second capture.

## 1.0.0

- `Client.capture`, with retries on timeouts and 5xx.
