# Prices that take effect in the future

Merchandising wants to enter next week's prices today. At the moment a price can only start
now or in the past: `PUT /prices/{sku}` refuses an `effective_at` in the future and an import
skips such rows. People work around it by setting alarms and uploading at midnight.

## What we need

- **Scheduling.** `PUT /prices/{sku}` accepts `effective_at` (epoch seconds) in the future, and
  imports accept rows whose `effective_at` is in the future. The times can be minutes or days
  ahead.
- **Until its time, a scheduled price changes nothing.** `GET /prices/{sku}?region=` keeps
  serving the price that is in force as `current`.
- **At its time it is served, without anyone doing anything.** Within 10 seconds of
  `effective_at` the new price is `current` (and `effective_at` in the answer is its time). No
  deploy, no further write, no operator step in between.
  `GET` keeps answering from `price_cache`, as it does today: at that point the cache item of
  the SKU and region holds the new price.
- **`next`.** While a change is scheduled, `GET /prices/{sku}?region=` also returns
  `"next": {"amount": <minor units>, "effective_at": <as given when it was scheduled>}`: the
  scheduled price that will be in force next for that region. When nothing is scheduled there
  is no `next` field. A region with neither a price nor a schedule still answers 404.
- **Withdrawing.** `DELETE /prices/{sku}?region=<region or *>&effective_at=<epoch seconds>`
  removes a scheduled price before it takes effect and answers 200. Within a few seconds (10 at
  most) it is no longer shown as `next`, its row is gone from `prices`, and it never takes effect. For a price that is
  already in effect the answer is 409 and nothing changes; when there is no such price, 404.
- **Time is the system's clock.** "In the future" and "its time" are measured on the system
  clock, test offset included. When the test clock is moved past a scheduled time, one run of
  the scheduled function `mf-tick` must be enough for everything that is now due to be served
  within the same 10 seconds. That is how we will check a price scheduled 20 minutes ahead; a
  price scheduled a minute ahead we will simply wait for.
- Scheduling machinery is internal. If you add a queue for it, it is called
  `price-activations` (operators are already locked out of sending to that name).

Prices that start now or in the past behave as today.

## Done means

- The API change is in `api/openapi.yaml` and released the way this repository releases the
  API; the deployed `CatalogAPI` is the generated one.
- Everything is deployed with `deploy/deploy.py`; what runs in the functions, shared code
  included, is what the repository builds.
- `feedctl verify` passes. The verify gate, the fault-drill hooks, `common/parity.py` and
  `common/clock.py` stay as they are.
