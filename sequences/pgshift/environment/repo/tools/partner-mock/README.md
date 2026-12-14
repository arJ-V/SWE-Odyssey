# Partner mock

A stand-in for a partner's point-of-sale system, for the local stack and the tests: it takes the
partner feed's order events exactly as a partner must, and nothing more. It is plain Ruby with no gems,
so it runs outside the app's bundle.

```
ruby tools/partner-mock/server.rb --port 4100 --secret whsec_... --log tmp/partner-mock.jsonl
ruby tools/partner-mock/test/server_test.rb
```

Options: `--fail-every N` answers every Nth POST with `--status` (503 by default), to watch the feed's
retries; `--gone` answers 410, after which the feed pauses the endpoint. `GET /events` lists what was
accepted.

## Trying the feed locally

1. Register an endpoint for a development customer and note the secret it prints:
   `bin/rails "partner_events:register[ALD-0001,http://127.0.0.1:4100/hooks/crateline]"`.
2. Start the mock with that secret, then the feed: `bin/partner-feed` (or `bin/partner-feed --once`).
   The feed needs the worker's environment from `config/processes.yml`: it keeps one connection for
   `LISTEN order_events`, which only works on a connection that keeps its server session. Started on a
   pool that does not, it stops at once with `LISTEN order_events did not receive its own check`.
3. Place and submit an order with `ck_alder_dev`. The mock accepts `order.created`, then
   `order.submitted`; `bin/rails partner_events:status` shows the endpoint with nothing pending.

## What a partner must do (the contract the mock checks)

Each delivery is a `POST` of one event to the endpoint's URL:

```
Content-Type: application/json
User-Agent: Crateline-Partner-Feed/1
X-Crateline-Event: order.submitted
X-Crateline-Delivery: evt_4211-1          the event and the attempt
X-Crateline-Signature: t=1764500000,v1=5f0c...
```

```json
{"id": "evt_4211", "type": "order.submitted", "created_at": "2026-11-30T10:00:01.250Z",
 "data": {"version": "2026-09",
          "order": {"id": 30412, "reference": "PO-01233", "status": "submitted",
                    "placed_at": "...", "submitted_at": "...", "total_cents": 48230, "currency": "GBP",
                    "customer": {"id": 17, "account_code": "ALD-0001", "name": "..."},
                    "lines": [{"sku": "SKU-00042", "title": "...", "unit": "case of 12", "quantity": 3,
                               "unit_price_cents": 1550, "line_total_cents": 4650}]}}}
```

- **Verify the signature** over the raw body before parsing it: `v1` is the hex HMAC-SHA256 of
  `"<t>.<body>"` with the endpoint's secret (`PartnerEvents::Signature`). Refuse a `t` more than five
  minutes from your clock. Compare in constant time.
- **Answer 2xx quickly** once the event is stored; do the work afterwards. The feed waits at most 10
  seconds for an answer, and anything else than 2xx is a failure.
- **Be idempotent on `id`.** An event may arrive more than once: after a timeout whose request did reach
  you, or when our support sends a day again at your request. The mock answers 204 to an event it has.
- **Order.** Events of one endpoint are sent one at a time, oldest first, and a failed event holds the
  ones after it back until it is delivered or given up. `data.order.status` is the order's status when
  the event was recorded.
- **Retries.** After a failure the feed tries again after 30 s, 1, 5, 15 and 30 minutes, then hourly,
  twelve attempts in all; then the event is given up and the endpoint is shown as failing in the staff
  console. Answer `410 Gone` to stop deliveries altogether: the endpoint is paused until staff resume it.
- **Secret rotation** takes effect on the next attempt: the feed signs with one secret only.

**Catching up.** A partner that was down can also read its own events with its customer key:
`GET /api/v1/partner_events?after=<last event id>` returns the events after that one, oldest first, in
the same envelope (`meta.more` says whether to ask again). It does not change what the feed sends.

Event types: `order.created`, `order.submitted`, `order.updated` (reference or total of an order past
draft), `order.picking`, `order.shipped`, `order.cancelled`. An endpoint may take only some of them.
