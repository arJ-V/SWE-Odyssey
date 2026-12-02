# LedgerAPI

REST API `LedgerAPI`, stage `prod`. In development the stage is reachable at

```
$AWS_ENDPOINT_URL/restapis/<api id>/prod/_user_request_/<path>
```

(`aws apigateway get-rest-apis` shows the id; `common/api_client.py` does this for tools.)
Requests and answers are JSON. Amounts are integers in minor units.

## POST /captures

```json
{"merchant_id": "mer-kestrel", "account_id": "kestrel-main", "client_ref": "ord-10492",
 "amount": 1250, "payer_ref": "card_846794034"}
```

| Field | |
|---|---|
| `merchant_id`, `account_id` | 3 to 40 lower-case letters, digits or dashes. The account must be the merchant's (or new). |
| `client_ref` | the merchant's own reference for this request, at most 80 characters |
| `amount` | positive integer, minor units |
| `payer_ref` | the payer, at most 64 characters |

Answers `202 {"status": "accepted", "capture_ref": "cap_..."}` when the request is on the
posting queue. The capture is in the ledger shortly afterwards; `transactions` has a row for
`capture_ref` once it is.

Errors: `400 {"error": "invalid_request", "detail": ...}` for a malformed request,
`422 {"error": "account_mismatch"}` for an account of another merchant,
`422 {"error": "amount_out_of_range"}` above the currency's `max_capture`.

## POST /capture-sync

Back office only (`runbooks/back-office-captures.md`). Body: `merchant_id`, `account_id`,
`amount`, `payer_ref`, `reference`. Posts before it answers:
`200 {"status": "posted", "capture_ref": "cap_...", "entries": 3}`.

## Adding or changing a route

Routes are listed in `deploy/components/payments_api.py` and handled in `services/intake/`
(one module per resource). See ADR-0007 for how a changed definition reaches the stage.
