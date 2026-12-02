# auditlake

<!-- sequence: auditlake | ticket prefix: AL | tool: lakectl -->

| | |
|---|---|
| Sequence id | `auditlake` |
| Ticket prefix | `AL` |
| Tool | `lakectl` |
| LocalStack services | `apigateway,dynamodb,iam,kinesis,kms,lambda,logs,s3,sqs,sts` |
| Time budget | 1800 s per ticket |

A tamper-evident audit log for a multi-tenant product. Services emit audit events; a collector
writes them as partitioned objects with a manifest that chains each object's hash to the one
before; personal data is replaced by tokens. The sequence fixes ingestion, adds an event type,
query pagination, event-time partitioning, erasure and retention, removes a legacy bucket, and
ends with a broken chain that only someone who knows every mutation path can explain.

## Components at the base

| Component | Resources | Role |
|---|---|---|
| `producers` | Lambdas `svc-accounts`, `svc-billing`, `svc-admin` (sample services using `common/audit.py`) | Emit audit events |
| `log_forwarder` | CloudWatch Logs subscription filters on the three services' log groups, Lambda `al-forwarder` | Turns structured log lines into audit events |
| `stream` | Kinesis `audit-stream` (key = tenant id) | Transport |
| `collector` | Lambda `al-collector` on the stream | Writes lake objects and index entries |
| `lake` | S3 `al-lake` (versioned, KMS `alias/al-lake`), keys `dt=<date>/tenant=<t>/part-<n>.jsonl.gz` | Storage |
| `index` | DynamoDB `lake_index` (PK `dt#tenant`, SK `part`): `min_ts`, `max_ts`, `count`, `sha256`, `prev_hash`, `kind` | Manifest and hash chain |
| `vault` | DynamoDB `token_vault` (PK `tenant#token`), KMS data keys | Token to value mapping |
| `query_api` | REST API `QueryAPI` (stage `prod`), Lambda `al-query` | `GET /events?tenant=&from=&to=&type=` |
| `legacy_raw` | S3 `al-legacy-raw`, dual-write branch in the collector | Old clear-text copy |

Operator scripts in `tools/`: `emit.py`, `seed.py`. Seed: 4 tenants, 14 days, about 20,000
events.

## House mechanisms (build into the base)

- **H1 Event taxonomy.** `taxonomy/<type>.yaml` declares each event type: required fields,
  which fields are personal data, retention class, whether it is tenant-scoped. `common/audit.py`
  refuses to emit an undeclared type. `lakectl verify` fails if a producer emits a type or field
  the taxonomy lacks, or passes a declared personal field without tokenizing.
- **H2 Hash chain.** Within a partition (`dt`, tenant) each index entry's `prev_hash` is the
  `sha256` of the previous part. `lakectl verify-chain [--tenant --dt]` recomputes hashes from
  the objects and checks links.
- **H3 Rewrite records.** An object may be replaced or removed only by writing an index entry of
  kind `rewrite` or `expired` that keeps the old hash and links old to new, so the chain can
  still be verified. The documented rule is that all such changes go through one function,
  `common/partition.py:mutate()`; at the base the function exists and nothing else needs it yet.
- **H4 Tokenization.** Personal values are replaced by `tok_<random>` at emit time; the value is
  stored in `token_vault` encrypted with a data key bound to the tenant. Query results show
  tokens unless the caller passes `reveal=true` with a tenant admin credential.
- **H5 Retention classes.** `policy/retention.yaml` maps classes (`90d`, `1y`, `7y`) to
  durations. Nothing enforces them at the base.

`lakectl` subcommands at the base: `deploy`, `verify`, `verify-chain`, `show-partition`.

## Platform facts

| ID | Fact | Fallback if the emulator does not show it |
|---|---|---|
| P1 | A logs subscription delivers base64 of gzip of JSON with a `logEvents` array, and sends control messages that carry no events | If subscription delivery is not emulated, a shim Lambda in `tools/` produces the same payload from log groups on a schedule |
| P2 | A Kinesis-triggered Lambda sees a batch again after a failure | None |
| P3 | In a versioned bucket, overwriting or deleting leaves earlier versions readable by version id | None |
| P4 | KMS `Decrypt` needs the same encryption context used to encrypt | Enforce in `common/crypto.py` |
| P5 | Listing objects returns at most 1,000 keys per page | None |
| P6 | A Lambda response is limited to about 6 MB, and API responses are smaller still | Enforce a 1 MB page cap in `al-query` |
| P7 | Concatenated gzip members form a valid gzip stream; reading only the first member silently truncates | None |
| P8 | A conditional put is the only safe way to claim a part number when two writers race | None |

## Chain

| ID | Kind | Title | Builds on |
|---|---|---|---|
| AL-01 | debug | Forwarded logs arrive garbled and events appear twice | base |
| AL-02 | feature | Data export events | AL-01 |
| AL-03 | feature | Query pagination and pruning | AL-01 |
| AL-04 | change | Partition by event time | AL-01, AL-03 |
| AL-05 | feature | Erasure requests | AL-02, AL-04 |
| AL-06 | feature | Retention enforcement | AL-04, AL-05 |
| AL-07 | removal | Remove the legacy clear-text bucket | AL-04, AL-05, AL-06 |
| AL-08 | incident | The chain does not verify | all |

Ticket specifications are in `tickets/`, one file per ticket.
