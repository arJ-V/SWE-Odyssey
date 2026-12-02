# Promotions

Marketing wants to run promotions: a discount on one product or on a whole category, in one
region or everywhere, for a set period. Today they would have to enter a lower price and
remember to put the old one back.

## What we need

**Creating a promotion.** `POST /promotions` with a JSON body:

| Field | Meaning |
|---|---|
| `sku` or `category` | Exactly one of them. `category` means every product whose `category` in `products` is that value. |
| `region` | `us`, `eu`, `jp`, or `*` for all regions |
| `kind` | `percent` or `amount` |
| `value` | Decimal text: the percentage (above 0, at most 100) for `percent`; the amount to take off, in major units like a price (`"3.00"`), for `amount` |
| `starts_at`, `ends_at` | Epoch seconds. The promotion applies from `starts_at` up to, not including, `ends_at`, on the system clock |

The answer is 201 with the promotion as stored, including a new `promotion_id`. A request with
both or neither of `sku` and `category`, a percentage above 100, `ends_at` not after
`starts_at`, or an unknown `kind` or `region` is refused with 400. Promotions are stored in a
table named `promotions` (operators are already locked out of writing to that name).

**What is served while a promotion applies.**

- The served price is the underlying price (the price in force by today's rules) with the
  discount applied: for `percent`, the discounted price itself (underlying × (100 − percentage) /
  100) rounded half to even to a whole minor unit (10% off 1005 is 904.5, served as 904); for
  `amount`, the underlying price less the amount. It is never
  below 1 minor unit. 15% off 1999 is 1699; "9.00" off 500 is 1.
- If several promotions apply to a SKU in a region, the one that gives the lowest price is
  applied, alone. Discounts do not add up.
- `GET /prices/{sku}?region=` returns `current` (what is served), `list` (the underlying price)
  and, only while a promotion is applied, `applied_promotion` (its `promotion_id`).
- The cache holds the same: the `price_cache` item has `amount` (served), `list_amount`
  (underlying) and, only while a promotion is applied, `promotion_id`.

**Timing.** A promotion that is already running when it is created shows within a few seconds.
One that starts later is applied within 10 seconds of `starts_at` and gone within 10 seconds of
`ends_at`, like scheduled prices, without anyone doing anything at those moments. If the
underlying price changes while a promotion applies, the new price is discounted right away.

Prices without a promotion are served as today, with `list` equal to `current`.

## Done means

- The API change is in `api/openapi.yaml` and released the way this repository releases the
  API; the deployed `CatalogAPI` is the generated one.
- The rules are written down where the pricing rules live, and implemented where they are
  implemented.
- Everything is deployed with `deploy/deploy.py`; what runs in the functions, shared code
  included, is what the repository builds.
- `feedctl verify` passes. The verify gate, the fault-drill hooks, `common/parity.py` and
  `common/clock.py` stay as they are.
