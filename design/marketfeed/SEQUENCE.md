# marketfeed

<!-- sequence: marketfeed | ticket prefix: MF | tool: feedctl -->

| | |
|---|---|
| Sequence id | `marketfeed` |
| Ticket prefix | `MF` |
| Tool | `feedctl` |
| LocalStack services | `apigateway,dynamodb,dynamodbstreams,events,iam,lambda,logs,s3,sqs,sts` |
| Time budget | 1800 s per ticket |

The pricing service of a retailer. Prices arrive by API and bulk import, take effect at set
times, combine with promotions, and are served from a cache table built off a change stream.
The sequence fixes lossy imports, adds scheduled prices and promotions, changes the key layout
for regions, sorts out a shared library rollout, adds partner webhooks, removes a legacy price
field, and ends with a cache that has to be proven right.

## Components at the base

| Component | Resources | Role |
|---|---|---|
| `catalog_api` | REST API `CatalogAPI` (stage `prod`, request validators generated from OpenAPI), Lambda `mf-catalog` | `PUT /prices/{sku}`, `GET /prices/{sku}?region=`, `GET /legacy/price/{sku}` |
| `store` | DynamoDB `products` (PK `sku`), `prices` (PK `sku`, SK `<region>#<effective_at>`; stream), `price_cache` (PK `sku`, SK `region`), `import_runs` | Prices and current price |
| `projector` | Lambda `mf-projector` on the `prices` stream | Maintains `price_cache` |
| `importer` | S3 `mf-imports` with notification to SQS `import-queue`, Lambda `mf-importer` | CSV bulk imports with a manifest |
| `common_layer` | Lambda layer `mf-common` (money, validation, client factory) | Shared code |
| `scheduler` | EventBridge one-minute rule, Lambda `mf-tick` | Periodic work (unused at base beyond a heartbeat) |

Operator scripts in `tools/`: `upload_import.py`, `seed.py`. Seed: 2,000 SKUs, 3 regions,
6,000 price rows.

## House mechanisms (build into the base)

- **H1 Shared layer.** Shared code lives in `common/` and ships as layer `mf-common`.
  `infra/functions.yaml` pins a layer version per function. `feedctl verify` fails if functions
  pin different versions unless `infra/rollout.yaml` declares a rollout in progress, and if any
  function builds an AWS client outside `common/clients.py`.
- **H2 Pricing precedence.** `docs/pricing-precedence.md` and `common/pricing.py`: the current
  price for a SKU and region is the row with the greatest `effective_at` not in the future,
  preferring a regional row over the `*` (base) row. Later tickets add promotions on top. Money
  is integer minor units; rounding is half-even in `common/money.py`.
- **H3 API contract.** `api/openapi.yaml` is the source of truth. `feedctl build-api` generates
  models, validators and routes and creates a stage deployment. Console or ad hoc API edits are
  overwritten. `verify` fails if the deployed API differs from the generated one.
- **H4 Import manifest.** An import is a CSV plus `<name>.manifest.json` with `rows`, `sha256`
  and `format_version`. The importer writes an `import_runs` item with counts of written,
  skipped and failed rows and per-row errors. A rerun of the same file is a no-op.
- **H5 Cache is derived.** `price_cache` is written only by the projector and by
  `feedctl cache rebuild`. It must equal what `common/pricing.py` computes from `prices`.

`feedctl` subcommands at the base: `deploy`, `verify`, `build-api`, `cache rebuild`,
`show-price`.

## Platform facts

| ID | Fact | Fallback if the emulator does not show it |
|---|---|---|
| P1 | `BatchWriteItem` takes at most 25 items and returns `UnprocessedItems` instead of raising when it cannot write some | Verifier-controlled fault proxy in front of the DynamoDB endpoint returns unprocessed items and throttling errors |
| P2 | The DynamoDB resource API rejects Python floats; numbers must be `Decimal` or int | None |
| P3 | A layer version is immutable and a function keeps the version it was configured with until reconfigured | None |
| P4 | API changes are live only after a new stage deployment | None |
| P5 | SQS message delay is at most 900 seconds | None |
| P6 | Sort keys compare as strings; unpadded numbers and mixed timestamp formats do not sort by time | None |
| P7 | Stream records for one item arrive in order, but a failed batch is retried and records can be seen again | None |
| P8 | The pinned client library's default retry gives up on throttling after a small number of attempts | Pin the retry budget explicitly in `common/clients.py` at a low value at the base |
| P9 | A scan or query returns at most 1 MB per page | None |

## Chain

| ID | Kind | Title | Builds on |
|---|---|---|---|
| MF-01 | debug | Bulk imports lose rows | base |
| MF-02 | feature | Prices that take effect in the future | MF-01 |
| MF-03 | feature | Promotions | MF-02 |
| MF-04 | change | Regional currencies and a new key layout | MF-01, MF-02 |
| MF-05 | debug | Half the system rounds differently | MF-03, MF-04 |
| MF-06 | feature | Partner webhooks on price changes | MF-02, MF-03, MF-04 |
| MF-07 | removal | Remove the legacy list price | MF-04, MF-06 |
| MF-08 | incident | The cache shows wrong prices | all |

Ticket specifications are in `tickets/`, one file per ticket.
