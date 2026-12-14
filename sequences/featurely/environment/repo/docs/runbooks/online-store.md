# Runbook: the online store

Redis, laid out by `featurely/online/keys.py` and encoded by `featurely/online/codec.py` (ADR 0003).

## Looking at it

- `bin/featctl inspect <entity> [--view V] [--raw]`: an entity's hashes, values decoded (or raw).
- `python3 tools/redis_top.py`: keys and fields per kind and view.
- `redis-cli -u "$(cat $FEATURELY_REDIS_URL_FILE)"` for anything else. The store's Redis user may
  read and write `fl:` keys only, and may not run administrative or dangerous commands (`KEYS`,
  `FLUSHDB`, `FLUSHALL`, `CONFIG`, ...): walk keys with `SCAN`.

## Loading it

`bin/featctl materialize --online` (job `online-daily`, 00:35Z) loads the run in force of every
online batch version; `bin/featctl deploy --component online` does the same after the key-format
check below. Values of the streaming versions are kept by the consumer (streaming.md).

## Expiry

Value hashes expire 7 days after their last write and counter hashes 9 days after: garbage
collection for entities that stopped appearing. Expiry runs on Redis's clock, which is not the house
clock, and never decides whether a value is current.

## Changing the key format

The keys of data already in the store change only with a new `KEY_FORMAT` (ADR 0003): when the
store's recorded format differs from the code's, deploy starts the online store afresh and rebuilds
everything in it. The golden vectors follow the encoder. A published version whose data moves has a
new slot: an amendment (ADR 0001).
