What a teammate who knows this system would tell you before you start:

- The served price is whatever is in `price_cache`, and only the projector writes that table,
  from the `prices` stream. The cache has to equal what the precedence rules compute from the
  rows: for a region, the newest row of that region that is not in the future, else the newest
  such base (`*`) row. So a future row must not reach the cache when it is written, and
  something has to make the projector recompute the SKU when the row's time comes.
- Do not carry the price in whatever triggers the activation. Recompute from the rows at that
  moment, otherwise a withdrawn or replaced price goes live.
- SQS will not delay a message by more than 900 seconds (the client factory raises the AWS
  error if you try), so a delayed message alone cannot cover "days ahead". The every-minute
  function `mf-tick` is there for periodic work; keep a record of what is pending that it can
  query by due time.
- The time comes from the shared clock module, which has a test offset (`feedctl clock
  advance`). Moving the clock triggers nothing by itself; a real delay keeps counting real
  seconds.
- Row sort keys are `<region>#<effective_at>` and compare as strings; API rows use epoch
  seconds, import rows the ISO text from the file.
- The API is generated: edit `api/openapi.yaml`, write the handler function, run
  `feedctl build-api`. Shared code ships as a layer: deploy everything in one run or
  `feedctl verify` fails on mixed layer versions.
