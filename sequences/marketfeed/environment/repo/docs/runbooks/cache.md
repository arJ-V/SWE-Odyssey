# Runbook: the price cache

`price_cache` is derived from `prices` (`adr/0005-derived-cache.md`).

```sh
bin/feedctl show-price SKU-00020            # rows, what the rules say, what the cache serves
bin/feedctl cache rebuild                   # recompute the cache from the tables
python3 tools/tail_logs.py mf-projector --grep cache_write_failed
```

`show-price` prints, for each region, the amount `common/pricing.py` computes from the rows
beside the amount in the cache and the row each came from. If they differ, the cache is wrong;
if they agree and the price is still not what merchandising expects, the question is about the
rows or about the precedence rules (`docs/pricing-precedence.md`).

`cache rebuild` invokes `mf-projector` with `{"op": "rebuild"}`. It reads `prices` and
`products`, recomputes every SKU and region, and writes the result. Operators cannot write the
cache themselves.

The projector logs one `stream_batch` line per batch with the number of records, cache items
written and records skipped; a record it could not apply is logged as `cache_write_failed`.
