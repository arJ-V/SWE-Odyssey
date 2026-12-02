# Regional currencies and a new key layout

Two things, to be done together because they touch the same rows.

**Currencies.** Until now every amount was treated as if it had two decimal places and nobody
recorded which currency it was in. The regions are getting real currencies: `us` and the base
price `*` are USD, `eu` is EUR, `jp` is JPY, which has no minor unit (1200 yen is the amount
1200, not 120000).

**Price history is out of order.** For some SKUs the "latest" price we serve is not the latest
one. It affects SKUs whose price rows were written partly through the API and partly by
imports, and SKUs with very old rows. Look at `SKU-00035` (`feedctl show-price SKU-00035`): the
US desk's correction of June 2025 is newer than the import of March 2025, and the base price of
2024 is newer than the opening price carried over from 2000, yet the older rows are served.

## What we need

**Rows.** Every row in `prices`, whoever wrote it and whenever, has

- `sk` = `<region>#<instant>`, the instant being the row's time in epoch **milliseconds**,
  zero-padded to 15 digits (`us#001748736000000`), so that a SKU's rows for a region sort by
  time;
- `effective_at` as a number of epoch seconds;
- `currency`, which is the currency of its region. Rows that exist today were entered in their
  region's currency and get that currency; their amounts do not change.

**Serving.** The price in force is the latest row by time, for every SKU, including while
rows in the old layouts still exist. `GET /prices/{sku}?region=` additionally returns
`currency` and `exponent` (the currency's number of decimal places: 2, 2 and 0), and
`effective_at` (also inside `next`) is always epoch seconds. A region served from a base row is
served in USD. Nothing is converted between currencies.

**Writing.**
- `PUT /prices/{sku}` takes an optional `currency`. If it is given and is not the region's
  currency, the request is refused with 400; if it is omitted, the region's currency is used.
  `price` is decimal text in the currency's major units: `"1200"` for JPY is the amount 1200,
  `"12.40"` for EUR is 1240.
- Imports get `format_version: 2` with the columns `sku,region,price,effective_at,currency`
  (optionally followed by `list_price`). A row whose `currency` is not its region's is skipped
  and reported by line with reason `currency_mismatch`. Format 1 files are still accepted and
  mean USD, so in a format 1 file only `us` and `*` rows are valid and `eu` or `jp` rows are
  skipped with `currency_mismatch`.

**Migrating what is there.** Existing rows are rewritten to the new layout, with no moment at
which a SKU is served a wrong price or none, and without losing a row: the number of rows does
not change. The migration is an operation of the data operations function,

    {"op": "migrate_price_keys", "limit": <rows per call>}   ->   {"migrated": <rows rewritten by this call>, "done": <bool>, ...}

invoked on `mf-dataops`, with `tools/migrate_price_keys.py` calling it until `done`. It can be
interrupted and resumed; `done` is true only when no row in an old layout is left; a call when
it is done changes nothing. A row whose rewritten copy cannot be written at the moment (the
table pushes back) must still be there afterwards, old layout or new, for a later call to pick
up. We will check exactly that, and that prices are served correctly before the migration, half
way through it and after it. When this ticket is done the migration has been run in this
account: no row in an old layout is left.

## Done means

- The API change is in `api/openapi.yaml` and released the way this repository releases the
  API; the deployed `CatalogAPI` is the generated one.
- The new import format is registered the way formats are registered here.
- Everything is deployed with `deploy/deploy.py`; what runs in the functions, shared code
  included, is what the repository builds.
- `feedctl verify` passes. The verify gate, the fault-drill hooks, `common/parity.py` and
  `common/clock.py` stay as they are.
