# Architecture

## Flow of an event

1. **A service records something.** The three sample services (`svc-accounts`, `svc-billing`,
   `svc-admin`) call `common/audit.py`. `emit()` puts the event on the Kinesis stream
   `audit-stream`, keyed by tenant. `log()` writes it as a line to the service's audit log group
   `/auditlake/<service>` instead; a subscription filter delivers those lines to `al-forwarder`,
   which puts them on the same stream. Either way the event is checked against the taxonomy and
   its personal values are replaced by tokens inside the service.
2. **The collector writes it.** `al-collector` receives batches from the stream. It sets aside
   events that do not conform (quarantine), groups the rest by tenant and writes one part per
   tenant: an object in `al-lake` and an item in `lake_index`. A clear-text copy goes to
   `al-legacy-raw` for the consumers that have not moved to the query API yet.
3. **Someone asks.** `GET /events` on `QueryAPI` (stage `prod`) is answered by `al-query`, which
   reads the tenant's objects for the requested range. A tenant's administrator may ask for the
   personal values behind the tokens.

## Resources

| Component (`deploy/components/`) | Resources |
|---|---|
| `stream` | Kinesis `audit-stream`, one shard |
| `lake` | S3 `al-lake`, versioned, default encryption with KMS `alias/al-lake` |
| `index` | DynamoDB `lake_index`: pk `<date>#<tenant>`, sort key `part` |
| `vault` | DynamoDB `token_vault` and `token_vault_backup`, KMS `alias/al-vault` |
| `legacy_raw` | S3 `al-legacy-raw`, versioned |
| `collector` | Lambda `al-collector`, event source mapping on `audit-stream` |
| `producers` | Lambdas `svc-accounts`, `svc-billing`, `svc-admin` |
| `log_forwarder` | Lambda `al-forwarder`, log groups `/auditlake/<service>` with subscription filters |
| `query_api` | Lambda `al-query`, REST API `QueryAPI`, stage `prod` |
| `ops` | Lambda `al-ops` |
| `seed` | Lambda `al-seeder` |

## An event

```json
{"id": "evt_5f0c2a9d81b34e7c9a10b2c4", "ts": "2026-03-09T14:07:31.512Z", "tenant": "t-acme",
 "type": "user.login", "source": "svc-accounts",
 "fields": {"actor_email": "tok_9b1de0a4c2f37e5d6a8b0c1d", "actor_ip": "tok_...", "method": "sso", "outcome": "success"}}
```

`ts` is when the thing happened, in UTC with milliseconds. `type` names a file in `taxonomy/`.
Events of types that are not tenant-scoped are stored under the tenant `_platform`.

## The lake

A **partition** is one tenant's events for one date. A partition consists of **parts**, numbered
from 1 in the order they were written. Part `n` is the object
`dt=<date>/tenant=<tenant>/part-<n, five digits>.jsonl.gz` and the index item with sort key
`<n, five digits>`. The object is gzip-compressed JSON lines, one event per line, ordered by
`(ts, id)`; `common/codec.py` produces the bytes. The index item carries what a reader needs
without opening the object (`count`, `min_ts`, `max_ts`) and the two hashes of the chain
(`sha256`, `prev_hash`).

The collector files a batch under the date on which it processes it, taken from the arrival time
of the batch's last record. Within a partition the parts are therefore in time order: a later
part holds later events.

Things outside partitions in the lake bucket: `quarantine/` (events the collector refused, with
the reason) and `_meta/` (small documents such as the seed manifest).

## Integrity, privacy, retention

Each of these has a decision record: the hash chain (`adr/0002`), how the content of a part may
change (`adr/0003`), tokens and the vault (`adr/0004`), retention classes (`adr/0005`). The rules
that can be checked by reading the repository are checked by `lakectl verify`; what is true of the
stored data is checked by `lakectl verify-chain`.
