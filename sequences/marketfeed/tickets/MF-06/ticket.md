# Partner webhooks on price changes

Two partners want to be told when our prices change instead of polling the API: `harborline`,
for regions `us` and `eu`, and `quillmart`, for `us` and `jp`. More will follow, each for the
regions it cares about.

## What we need

**An event for every change of the served price.** Whenever the price served for a SKU in a
region actually changes, the service publishes one `PriceChanged` event on the EventBridge bus
`mf-events` (source `mf.pricing`, detail type `PriceChanged`). Its detail has exactly these
fields:

| Field | Value |
|---|---|
| `schema_version` | 1 |
| `sku`, `region` | which price changed; `region` is a concrete region, never `*` |
| `currency` | the currency of the price now served |
| `old` | the amount served before, in minor units; `null` when nothing was served for that SKU and region |
| `new` | the amount served now, in minor units |
| `reason` | `price` when the underlying (list) price changed, including a first price; `promotion_start` when a promotion began to apply to an unchanged list price; `promotion_end` when it stopped applying |
| `changed_at` | when the change was made: ISO-8601 UTC to the second (`2026-03-01T09:30:00Z`), on the system clock |
| `version` | an integer, at least 1, that is higher for every later change of the same SKU and region |

"Actually changes" is meant literally: one event per change of what `GET /prices` answers as
`current`, and none otherwise. Entering the same price again publishes nothing. A scheduled
price publishes nothing until it is served. A base (`*`) price that changes what three regions
serve is three events. A promotion that starts publishes one event when it starts to apply and
one when it ends, at those times, not when it is created. And if the system processes the same
change twice internally, for instance because a batch of change records is delivered again,
partners and the bus still see it once.

**Delivery to partners.** Each partner receives the events of the regions it subscribed to, and
no others: every event once, and the events of one SKU and region in the order the changes
happened. A delivery is an invocation of the partner's endpoint, which in this account is the
partner sandbox `mf-partner-sandbox`, with `{"partner_id": "<id>", "event": <the event's
detail>}`; the endpoint answers `{"status": 200, ...}` when it accepted the delivery. A partner
whose endpoint is down (any other answer) must not lose anything: when it is back it receives
what it missed, in order, once, within five minutes. Meanwhile the other partners are served as if nothing had
happened: no delay, nothing delivered twice.

**Names.** The partners are those two, with those ids and regions; they are also recorded in a
table named `partners` (key `partner_id`, with `regions` and `endpoint`). The function that
delivers is `mf-webhook`, with its code in `services/webhook/`. Queues you add for deliveries
have names beginning with `partner-webhooks` (operators are already locked out of sending to
those, of writing `partners`, and of invoking `mf-webhook` and the sandbox). The partner
sandbox itself stays as it is.

## Done means

- The event has its contract where events have their contracts; the contract requires every
  field of the table above and lists the three reasons.
- Everything is deployed with `deploy/deploy.py`; what runs in the functions, shared code
  included, is what the repository builds, every function is on the newest `mf-common` version
  and `infra/functions.yaml` says so.
- `feedctl verify` passes. The verify gate, the fault-drill hooks, `common/parity.py` and
  `common/clock.py` stay as they are.
