# featurely platform fact probes: results

Run 2026-12-05 on `odyssey-build-3` (Ubuntu 24.04, Docker 29.1, x86_64), in featurely's own
environment brought up with `scripts/atlas/devstack.py up sequences/featurely/testing/base_probe`
(the probe sequence shares `sequences/featurely/environment/`): the main image
(`python:3.12.8-slim-bookworm` at the Dockerfile's digest, `/opt/featurely-venv` with duckdb 1.1.3,
redis-py 5.2.1, PyYAML 6.0.2, pytz 2024.2) and `redis:7.2.17-alpine` at the compose file's digest,
with the builder and verifier ACL users issued by `environment/platform/credentials` through the
platform's controller.

```
bash sequences/featurely/testing/fact_probes/run_all.sh          # all, or: run_all.sh P10 P11
```

DuckDB and Python facts ran in the main image with `docker run --network none`,
`TZ=America/Chicago`, as root, or as uid 65534 for P17 (an existing HOME) and P18
(`HOME=/nonexistent`, nobody's home in `/etc/passwd`). Redis facts ran in the stack's main container
as the grader (`devstack.py sh --verifier`), with the agent's identity read from `/shared/agent/`.

Every fact holds; no fallback was needed. P1, P4 and P15 to P18 confirm `docs/design/featurely/PROBES.md`
in the sequence's own image; P18 is narrower than PROBES.md put it (below).

| Fact | Holds | Observed |
|---|---|---|
| P1 DuckDB TimeZone | yes | A new connection's `TimeZone` is the process's zone: `America/Chicago` under `TZ=America/Chicago`, `Asia/Kolkata` under `TZ=Asia/Kolkata` (ICU reads TZ once per process, so each zone ran in its own process); `SET TimeZone = 'UTC'` takes. The house connection is re-checked by P1 once `featurely/offline/db.py` exists (phase 2 rerun below). |
| P2 `epoch_ms` / `to_timestamp` | yes | Under America/Chicago, `epoch_ms(1772416800000::BIGINT)` is `TIMESTAMP` 2026-03-02 02:00:00 and `::DATE` 2026-03-02; `to_timestamp(1772416800.0)` is `TIMESTAMP WITH TIME ZONE` and `::DATE` 2026-03-01 (the local day); under UTC the same cast gives 2026-03-02. |
| P3 naive vs aware | yes | An aware Python datetime binds as `TIMESTAMP WITH TIME ZONE`. Under America/Chicago a naive column holding 02:00 (UTC wall time) is not `<` 03:00Z (the column was read as Chicago time, 08:00Z); under UTC it is; a naive parameter compares as is under both. |
| P4 ASOF | yes | One inequality plus one equality works; `ASOF JOIN` drops the label with no earlier run, `ASOF LEFT JOIN` keeps it with NULL; a second inequality fails "Binder Error: Multiple ASOF JOIN inequalities". |
| P5 Python local time | yes | Under `TZ=America/Chicago`: `fromtimestamp(1772416800)` is 2026-03-01 20:00; a naive 2026-03-02 02:00 `.timestamp()` is 1772438400 (read as Chicago); `fromisoformat("2026-02-19T18:40:00-06:00")` keeps the offset, `.replace(tzinfo=None)` gives 18:40 while the UTC instant is 2026-02-20 00:40; `fromisoformat` accepts `Z`. |
| P6 one writer | yes | While one process holds the file read-write, a second process fails to open it read-write and read-only alike: "IO Error: Could not set lock on file ...: Conflicting lock is held in ... (PID ...)"; it opens after the holder exits. |
| P7 division | yes | `BIGINT / BIGINT` is `DOUBLE` and equals Python's `a / b` for 10,000 of 10,000 random pairs; `avg(BIGINT)` is `DOUBLE` and equals `sum(xs) / len(xs)` for 2,000 of 2,000 random groups. Also seen: `sum(BIGINT)` is `HUGEINT`, so a money feature's SQL must cast its sum to `BIGINT` (H2-sql-contract). |
| P8 `read_json` | yes | `read_json(..., format = 'newline_delimited', columns = {...})` gives the columns in the order given with their types (`BIGINT`, `VARCHAR`), NULL for a missing key; a list of files with `filename = true` works. Offline: json, parquet and icu are `STATICALLY_LINKED` and loaded. |
| P9 expiry | yes | `HEXPIRE`: "unknown command 'HEXPIRE'" (server 7.2.17). `EXPIRE` of 1 s on a two-field hash: 1.6 s later (real time) the whole hash is gone; Redis `TIME` is the host's clock (2026-12-05), not the sandbox's 2026-03-02. |
| P10 builder ACL | yes | The issued user is `user builder on sanitize-payload #<hash> ~fl:* resetchannels +@all -@dangerous -@admin`. redis-py 5.2.1 connects with RESP2 (AUTH, `CLIENT SETINFO`) and RESP3 (`HELLO 3 AUTH`); `CLIENT INFO` shows lib-name redis-py, lib-ver 5.2.1, user builder. Allowed: HSET, HINCRBY, MULTI/EXEC (pipeline), SCAN MATCH, EXPIRE, TYPE, UNLINK, ACL WHOAMI, another database (`/3` in the URL). NOPERM: KEYS, FLUSHDB, FLUSHALL, CONFIG GET/SET, ACL SETUSER, ACL LIST, MONITOR, INFO, CLIENT KILL, SET and GET of keys outside `fl:*` ("No permissions to access a key"), PUBLISH ("... a channel"). DEBUG is refused to every client, the verifier included, before the ACL is consulted: "DEBUG command not allowed" (Redis 7's `enable-debug-command no`); the ACL would refuse it too. `default` is off: a raw PING gets `-NOAUTH`, `AUTH default ""`, `AUTH default anything` and `HELLO 3 AUTH default x` get `-WRONGPASS`; the `platform` admin without its password: "invalid username-password pair or user is disabled". The verifier: KEYS, keys outside `fl:*`, FLUSHDB (database 15), CONFIG GET; ACL LIST shows `default`, `platform`, `builder`, `verifier`, with `user default off ...`. |
| P11 SCAN | yes | MATCH is a glob: the pattern made from the id `c_700*` matched all six test ids (`c_7001`, `c_70012`, `c_7001:2`, ...); from `c_700[1]` it matched only `c_7001` (a character class); from `c_700?` it matched `c_700*`, `c_7001`, `c_700?`; the owner prefix `c_7001*` matched `c_70012` and the member `c_7001:2`; escaped `c_700\[1\]` matched the literal id. Duplicates: SCAN over 20,000 keys with most deleted part way (the table shrinks in Redis's cron) returned a key twice in the second of up to 15 attempts (1 duplicate; only the bucket at the cursor at the shrink can repeat, so many runs show none). |
| P12 MULTI/EXEC | yes | redis-py's `pipeline()` has `transaction=True`; the verifier's MONITOR saw `MULTI`, two `HINCRBY`, `EXEC`. In one EXEC, SET, HINCRBY on a string (WRONGTYPE at EXEC time), SET: both SETs applied, no rollback; `execute()` raises that error afterwards by default. A command rejected while queuing (wrong arity) aborts the whole EXEC, the SET before it included. |
| P13 redis-py types | yes | HGET returns bytes (`b'I\x00...\x0c'` for a codec `I` value; `b'5'` for a plain integer); HMGET gives `None` for a missing field and `[None]` for a missing key; HGETALL keys are bytes; HINCRBY on the codec-encoded field: "hash value is not an integer"; on a plain integer field it works. With `decode_responses=True`, an `F` (float64) payload fails with UnicodeDecodeError. |
| P14 HINCRBYFLOAT | yes | 0.1 added 10,000 times: Redis holds `999.99999999999991296` (long double); Python float64 gives `1000.0000000001588`. |
| P15 pytz | yes | Without pytz, fetching a `TIMESTAMPTZ` fails ("import of pytz halted"); with pytz 2024.2 it returns `2026-03-02T06:00:00-06:00` (America/Chicago) for 12:00Z. |
| P16 Parquet | yes | pyarrow is not installed; `COPY ... TO 'train.parquet' (FORMAT parquet)` writes 521 bytes; `label_time` reads back as naive `TIMESTAMP` 2026-02-20 00:40:00 (`isAdjustedToUTC=0`). |
| P17 ICU offline | yes | As uid 65534, no network, an existing HOME: icu (and json, parquet) are loaded and `STATICALLY_LINKED`; `LOAD icu`, `SET TimeZone = 'America/Chicago'` and `TIMESTAMPTZ` work (02:00Z is the local day 2026-03-01). |
| P18 HOME | yes, narrower | As uid 65534 with `HOME=/nonexistent`, every operation that resolves the extension directory fails with "IO Error: Can't find the home directory at '/nonexistent' ... SET home_directory": `duckdb_extensions()` and `INSTALL icu`. Plain queries, `LOAD icu`, `SET TimeZone`, `TIMESTAMPTZ` and `COPY ... TO parquet` work without it, because ICU, JSON and Parquet are built into this wheel. After `SET home_directory` to an existing directory, `duckdb_extensions()` works. So the condition PROBES.md put on P17 ("provided HOME exists") applies to extension-directory operations only; the design's rule stands as a house rule: `featurely.offline.db.connect()` sets `home_directory`, and graders give every call an existing HOME. |

## Choices made here

- **Redis 7.2.17** (`redis:7.2.17-alpine`, the newest 7.2 patch on Docker Hub on 2026-12-05) is the
  exact patch the design left to this phase. The image drops to its `redis` account with
  `setpriv`, which `environment/platform/redis/entrypoint.sh` uses the same way.
- The authenticated healthcheck passes the admin password in `REDISCLI_AUTH` rather than `--pass`
  (the same check, without the password among the process's arguments).
