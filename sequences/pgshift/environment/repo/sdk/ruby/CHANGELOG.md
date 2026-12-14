# crateline_client changelog

## 2.1.0 (2026-09)

- `client.orders.place(reference:, lines:, submit:)`: a draft and its lines in one call; on a failed line
  the error carries the draft's `order_id`.
- `client.invoices.save_pdf`, `client.invoices.open_total_cents`.
- `client.products.by_sku` and `index_by_sku`.
- `client.staff.flag_on?`.
- Errors carry the answer's `X-Request-Id` as `request_id` (quote it when you write to us).
- `FeatureDisabled` for the API's 422 `feature_disabled`.

## 2.0.0 (2026-06)

- A gem (`crateline_client.gemspec`) instead of one file to copy. `sdk/ruby/crateline_client.rb` loads it.
- Resources and models: `client.orders.find(id)` answers a `CratelineClient::Order` with `placed_at` a
  Time, `lines` as `OrderLine`s, `customer` as a `CustomerRef`. Unknown fields stay readable with `[]`.
- Lists: `list` (one page) and `each` (every page, fetched as needed).
- Error subclasses by the API's error code; `ConnectionFailed` when a request never got an answer.
- The cookie jar honours Path, Max-Age, Expires and Secure.
- Tests (`test/`), against a stand-in transport.
- The 1.x calls (`get`, `post`, `patch`, `delete` with a path) still work and still answer Hashes.

## 1.2.0 (2025-04)

- Retries a request that failed to connect, or that answered 502, 503 or 504, up to three times.
- Keeps the cookies the API sets and sends them back.

## 1.0.0 (2024-03)

- One file, `crateline_client.rb`: `get`, `post`, `patch`, `delete` with a key, JSON in and out.
