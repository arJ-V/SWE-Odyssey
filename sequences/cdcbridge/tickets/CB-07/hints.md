- The dump (`modules/dump`) copies `SELECT * FROM app.catalogue_v`, the storefront's view, which
  exists only in `shop` (`cdcctl source describe app.catalogue_v` prints it): products that are not
  discontinued (or are, with stock on order); one row per region with its `price_lists` price; and
  per contract account (`price_overrides`) the override effective on the day
  (`valid_from <= day < valid_to`, the latest `valid_from` when several apply), a fixed `price` or a
  `discount_pct` off the account's regional list price, rounded to cents.
- `products` is listed in `tables.yaml` but not in the publication, and is REPLICA IDENTITY NOTHING
  (it has a primary key: set DEFAULT first). `price_overrides` is unpublished and has no primary key:
  identify it by `price_overrides_key_uk` `(product_id, account_id, valid_from)`.
- `raw.products` rows were written by the dump, not the stream: resync them. Past days of
  `marts.price_history` come from `dump.catalogue_daily`, which must stay.
- More readers than the catalogue feed: `marts.category_mix` reads `catalogue_current`;
  `marts.price_changes` (and the `price-changes` export) read `price_history`, so days after the
  dump's last one must come from the stream's catalogue; the dq rule
  `catalogue_one_list_price_per_region` reads `catalogue_current`.
