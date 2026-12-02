What a teammate who knows this system would tell you before you start:

- The API is generated from `api/openapi.yaml`. An operation is retired by marking it
  `x-mf-gone` in the contract (see `GET /v0/price/{sku}`): the generator then makes it a gateway
  route that answers 410 without invoking the function, and `feedctl build-api` regenerates,
  syncs the gateway and creates the stage deployment. A change made on the gateway by hand, or
  only in the handler, is not what `feedctl verify` and review look at, and gateway changes are
  not live until a new stage deployment exists.
- Import formats are registered in three places that `feedctl verify` keeps in agreement: the
  contract `contracts/imports/v<N>.json`, the importer's format table, and a sample file with a
  manifest in `samples/imports/`. The importer already refuses a file whose header is not its
  format's header (`bad_header`).
- Events: a contract per version in `contracts/events/`, with `schema_version` fixed to that
  version; code publishes through the shared events module with a literal detail type and
  version. The projector publishes `PriceChanged` at the one place where it writes a cache item,
  and each cache item carries a `version` that the write is conditional on. Deleting the cache
  item would restart that count; keep the item and mark it instead.
- Operators and deploys cannot write `products`; data changes are operations of `mf-dataops`,
  and the `migrations` deploy component is where a deploy runs them. A scan returns at most 1 MB
  per page and `products` is larger than that. `products` has no stream, so removing the
  attribute does not make the projector recompute anything by itself.
- After changing shared code, `deploy.py --all` publishes the layer and rolls every function to
  it; deploying single components does not move layer versions.
