# Architecture

## Components

| Component (`deploy/components/`) | Resources | Role |
|---|---|---|
| `common_layer` | Lambda layer `mf-common` | The shared code in `common/` |
| `store` | Tables `settings`, `products`, `prices` (stream), `price_cache`, `import_runs`, `sandbox_deliveries`; function `mf-dataops` | Data, and the function that seeds it |
| `catalog_api` | REST API `CatalogAPI` (stage `prod`), function `mf-catalog` | The public API |
| `projector` | Function `mf-projector` on the `prices` stream | Maintains `price_cache` |
| `importer` | Bucket `mf-imports`, queue `import-queue`, function `mf-importer` | Bulk imports |
| `scheduler` | Rule `mf-tick-every-minute`, function `mf-tick` | Periodic work (a heartbeat today) |
| `partner_sandbox` | Function `mf-partner-sandbox` | Stand-in for partner endpoints (`runbooks/partner-sandbox.md`) |

## Data

**`products`** (key `sku`): name, category, description, supplier, and `list_price`, the USD list
price in minor units that the old storefront still reads through `GET /legacy/price/{sku}`.

**`prices`** (key `sku`, sort key `sk`): one row per price decision. `sk` is
`<scope>#<effective_at>`, where scope is a region (`us`, `eu`, `jp`) or `*`, the base price for
regions without a row of their own. Rows written by the API carry `effective_at` as epoch
seconds; rows written by the importer carry the ISO-8601 instant from the file. Each row has
`region`, `amount` (minor units), `effective_at`, `source` (`api` or `import`) and, for imports,
`import_id`. The table has a stream with old and new images.

**`price_cache`** (key `sku`, sort key `region`): the price in force for a SKU in a concrete
region: `amount`, `effective_at`, `source_key` (the `sk` of the row it came from, or
`list_price`). `GET /prices/{sku}?region=` reads only this table. It is derived data: see
`adr/0005-derived-cache.md` and `pricing-precedence.md`.

**`import_runs`** (key `import_id`): one item per import (`adr/0004-import-manifest.md`).

**`settings`** (key `name`): operational switches and markers: `clock` (test offset), `fault_drill`,
`sandbox:<partner>`, `heartbeat`, `seed`.

## Flows

*Price by API.* `PUT /prices/{sku}` with `{"region", "price", "effective_at"?}`. The gateway
validates the body against the contract, `mf-catalog` converts the decimal price to minor units
and writes the row. The stream hands the change to `mf-projector`, which writes the cache items
it affects.

*Bulk import.* An operator uploads `<name>.csv` and then `<name>.manifest.json` under
`s3://mf-imports/incoming/`. The manifest's arrival sends a message to `import-queue`;
`mf-importer` reads both objects, writes the rows and records the run. From there the rows travel
the same stream as API writes.

*Read.* `GET /prices/{sku}?region=` answers from `price_cache`: `current` (minor units) and
`effective_at`, or 404 when the SKU has no price in that region.

## Things that hold everywhere

- AWS clients come from `common/clients.py` (`adr/0002-shared-layer.md`).
- The time comes from `common/clock.py` (`adr/0008-system-clock.md`).
- Money is integer minor units (`adr/0001-money-minor-units.md`).
- The public API is generated from `api/openapi.yaml` (`adr/0003-api-contract.md`).
- Operators and deploys cannot write the catalogue tables directly (`adr/0009-protected-data.md`).
- The `prices` stream delivers the changes of one row in the order they happened. A batch the
  consumer fails on is delivered again, from its first record.
