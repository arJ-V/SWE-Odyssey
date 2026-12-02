# Pricing precedence

What `GET /prices/{sku}?region=R` must answer, and therefore what `price_cache` must hold. The
rules are implemented once, in `common/pricing.py`; the projector, the cache rebuild and
`feedctl show-price` all go through it.

1. **Candidates.** The SKU's price rows for region `R`. If there are none, the SKU's base rows
   (scope `*`). A regional row always wins over a base row, however old the regional row is.
2. **In force.** Among the candidates, the row with the greatest `effective_at` that is not in
   the future. "The future" is measured on the system clock (`common/clock.py`).
3. **No rows.** A SKU with no candidate row is served from its product's `list_price`
   (`source_key` `list_price`); without that, it has no price and the API answers 404.

The served `amount` is the row's amount, in minor units.

## Rounding

Wherever an amount has to be rounded to a whole number of minor units (decimal input with more
places than the currency has, a percentage), it is rounded half to even: 0.5 goes to 0, 1.5 and
2.5 go to 2. Rounding lives in `common/money.py`; nothing else rounds.
