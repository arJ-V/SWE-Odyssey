What a teammate who knows this system would tell you before you start:

- What is served is what `price_cache` holds, and it must be exactly what the shared pricing
  rules compute. Only the projector writes the cache. A discount computed in the API handler
  leaves the cache holding the undiscounted price, which is wrong by the house rule and is
  checked.
- The pricing rules are implemented once in the shared pricing module and documented in
  `docs/pricing-precedence.md`; extend both. Money is integer minor units; do the percentage
  with `Decimal` and round half to even. The shared money module's own rounding is not half to
  even at the moment, so do not lean on it for this.
- Things that happen at a set time go through activations: record an activation for the SKU at
  that time (the projector gets a message on `price-activations` then, from a delayed message
  if it is less than 900 seconds away, otherwise from `mf-tick`) and make sure that recomputing
  the SKU at that moment gives the right answer. A promotion's start and its end are two such
  times for every SKU it concerns.
- A new promotion has to make the projector recompute the SKUs it concerns: give the table a
  stream and map it to the projector, as `prices` is. Tables and their streams are declared in
  `infra/tables.yaml`.
- The API is generated: edit `api/openapi.yaml`, write the handler, run `feedctl build-api`.
  Send JSON with `content-type: application/json` or the gateway rejects the body.
- Shared code ships as a layer: deploy everything in one run or `feedctl verify` fails on mixed
  layer versions.
