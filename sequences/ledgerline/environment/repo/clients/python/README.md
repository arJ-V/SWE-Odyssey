# ledgerline_client

The Python client merchants' integrations use to call ledgerline (standard library only, Python
3.9 or later). Three parts:

| | API | What for |
|---|---|---|
| `Client` | LedgerAPI | captures and refunds, retried without ever posting twice |
| `PortalClient` | MerchantAPI | balances, transactions, payouts, refunds, disputes, statements |
| `webhooks` | (incoming) | `verify()` the signature of a webhook delivery |

The API reference is `docs/api.md` (LedgerAPI), `docs/api-portal.md` (MerchantAPI) and
`docs/api-webhooks.md` (webhooks).

## Payments

```python
from ledgerline_client import Client

client = Client(base_url, merchant_id="mer-example")
answer = client.capture("example-main", 1250, payer_ref="card_846794034", client_ref="ord-10492")
refund = client.refund(answer["capture_ref"], 500, client_ref="rma-2291")
```

A request that times out, loses its connection, or is answered 429 or 5xx is retried with the same
body, `client_ref` included, up to `retries` times, waiting `backoff`, then twice that, four
times, ... (or what a `Retry-After` asks, when longer, up to `max_wait`): the ledger treats a
repeat of a request as the same request (docs/adr/0003-idempotency.md). Pass your own `client_ref`
(your order id, your return id); without one the client makes one up per call, which is safe for
retries within the call but not across calls: if your process dies after sending and you call
again, only your own reference makes the second call the same request.

Errors the API answers (4xx) raise `ApiError` at once, with `status`, `body` and `code` (the
answer's `error`, for example `amount_out_of_range` or `refund_exceeds_capture`). A request whose
every attempt failed raises the last failure: an `ApiError` for a 5xx, the network error otherwise.
Amounts are integers in minor units of the account's currency.

## The portal's data

```python
from ledgerline_client import PortalClient

portal = PortalClient(merchant_api_url, merchant_id="mer-example")
portal.balance("example-main")
for payout in portal.iter_payouts("example-main", since="2027-01-01"):
    print(payout["payout_ref"], payout["amount"], payout["returned"])
page = portal.disputes("example-main", status="open")          # one page: page.items, page.next_cursor
```

Lists come in pages of at most `limit` items (default 50, at most 200); `iter_payouts`,
`iter_refunds`, `iter_disputes` and `iter_statements` follow `next_cursor` to the end. Every portal
call is a read and is retried like the payment calls.

## Webhooks

```python
from ledgerline_client import webhooks

def handle(request_body: bytes, headers: dict) -> int:
    try:
        event = webhooks.construct_event(request_body, headers, ENDPOINT_SECRET)
    except webhooks.SignatureError:
        return 400
    if already_handled(event["id"]):
        return 200
    ...
    return 200
```

`verify()` (and `construct_event()`, which takes the request's headers) accepts a delivery only
when its signature matches the body under your endpoint's secret and was made within five minutes
(`tolerance`). Give it the body exactly as received. During a secret rotation pass both secrets,
newest first. Deliveries are at least once and in no particular order: keep the event ids you have
handled. `sign()` and `signature_header()` make signed bodies for your own tests.

## Versions

`CHANGELOG.md`. The library follows the APIs: a field the API adds appears in answers without a
new release; nothing is removed from an answer without a new major version of the API.
