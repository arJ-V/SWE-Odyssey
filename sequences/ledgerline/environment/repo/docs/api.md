# APIs

Three REST APIs, each with a `prod` stage. In development a stage is reachable at

```
$AWS_ENDPOINT_URL/restapis/<api id>/prod/_user_request_/<path>
```

(`aws apigateway get-rest-apis` shows the ids; `common/api_client.py` does this for tools.)
Requests and answers are JSON. Amounts are integers in minor units.

## LedgerAPI (merchants' checkouts and the back office)

### POST /captures

```json
{"merchant_id": "mer-example", "account_id": "example-main", "client_ref": "ord-10492",
 "amount": 1250, "payer_ref": "card_846794034", "processor_ref": "ch_3Pq8RfE2xk4UdK7a"}
```

| Field | |
|---|---|
| `merchant_id`, `account_id` | 3 to 40 lower-case letters, digits or dashes. The account must be the merchant's (or new). |
| `client_ref` | the merchant's own reference for this request, at most 80 characters |
| `amount` | positive integer, minor units |
| `payer_ref` | the payer, at most 64 characters |
| `processor_ref` | optional: the processor's charge id of the payment |

Answers `202 {"status": "accepted", "capture_ref": "cap_..."}` when the request is on the
posting queue. The capture is in the ledger shortly afterwards; `transactions` has a row for
`capture_ref` once it is. A merchant that is not onboarded gets its request rejected by the
poster (`merchant_not_onboarded` in the request's idempotency record).

Errors: `400 {"error": "invalid_request", "detail": ...}` for a malformed request,
`422 {"error": "account_mismatch"}` for an account of another merchant,
`422 {"error": "amount_out_of_range"}` above the currency's `max_capture`.

### POST /capture-sync

Back office only (`runbooks/back-office-captures.md`). Body: `merchant_id`, `account_id`,
`amount`, `payer_ref`, `reference`. Posts before it answers:
`200 {"status": "posted", "capture_ref": "cap_...", "reference": "...", "entries": 3}`.

### Adding or changing a route

Routes are listed in `deploy/components/payments_api.py` and handled in `services/intake/`
(one module per resource). See ADR-0007 for how a changed definition reaches the stage.

## AdminAPI (the operator console)

Every request carries `X-Operator: <team>`. Routes: `deploy/components/console.py`; behaviour:
`runbooks/console.md`. `bin/ledgerctl merchants|terms|holds|audit` is the usual client.

## MerchantAPI (the merchant portal)

Every request carries `X-Merchant-Id: <merchant id>`; a merchant sees its own merchant accounts.

| Route | Answer |
|---|---|
| `GET /accounts/{account_id}/balance` | `{"account_id", "merchant_id", "currency", "pending", "payable", "paidout"}` |
| `GET /accounts/{account_id}/transactions?since=YYYY-MM-DD` | the pending account's entries, newest first, at most 200: `seq`, `posted_at`, `type`, `txn_ref`, `side`, `amount`, `payer` |
| `GET /accounts/{account_id}/statements/{date}` | `{"key", "statement"}`: the day's statement as `ll-statements` wrote it |
