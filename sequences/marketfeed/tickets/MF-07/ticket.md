# Remove the legacy list price

The old storefront has been switched off. It was the last reader of `list_price`, the USD price
that every product item carries from the days before price rows. The attribute keeps causing
confusion (it is not in the product's region's currency, it is not what we serve, and a SKU
without price rows is quietly served from it), so it goes, everywhere.

## What we need

- **The route.** `GET /legacy/price/{sku}` is retired the way this API retires operations: it
  stays in the contract as a retired operation, the gateway answers `410` for it, and the
  function no longer has code for it.
- **The data.** No item in `products` has a `list_price` attribute any more. All of them, not
  only the ones a quick look shows.
- **No more fallback.** A SKU that has no price row in force for a region has no price there:
  `GET /prices/{sku}?region=` answers 404, whatever its product item says. That goes for the
  SKUs that are served from their list price today (`SKU-00025` is one; it has no price rows):
  when this is done they answer 404 in every region.
- **Partners are told.** When a SKU stops being served in a region, that is a change of the
  served price: one `PriceChanged` event with `old` the amount that was served, `new` `null`,
  `reason` `price`, and `currency` the currency of the amount that was served. That includes the
  SKUs that lose their list-price fallback through this change: each subscribed partner receives
  one such event per region. `version` keeps counting across the gap: when the SKU gets a price
  again later, that event has `old` `null` and a higher `version` than the one before.
- **The event contract.** `new` could not be null so far. The contract is revised as a new
  version: `contracts/events/PriceChanged.v2.json`, in which `new` is an integer or null, and
  from now on every `PriceChanged` event is published as version 2 (`schema_version` 2). The
  other fields are as they were.
- **Imports.** New `format_version: 3`: the columns `sku,region,price,effective_at,currency` and
  nothing else. A format 3 file that has a `list_price` column is refused like any file with a
  wrong header (run `failed`, reason `bad_header`, nothing written). Files in formats 1 and 2
  may still have the column: they are imported as before, the column is ignored (nothing is
  written to `products`), and the run record gets `"warnings": ["list_price_ignored"]`. A run
  with nothing to warn about has no or an empty `warnings`.

## Done means

- The API change is in `api/openapi.yaml` and released the way this repository releases the
  API; the deployed `CatalogAPI` is the generated one.
- The new import format and the new event contract version are registered the way formats and
  contracts are registered here.
- Everything is deployed with `deploy/deploy.py` (the data changes included: when the deploy has
  run, the products are clean and the SKUs above are no longer served); what runs in the
  functions, shared code included, is what the repository builds, on the newest `mf-common`
  version.
- `feedctl verify` passes. The verify gate, the fault-drill hooks, `common/parity.py`,
  `common/clock.py` and the partner sandbox stay as they are.
