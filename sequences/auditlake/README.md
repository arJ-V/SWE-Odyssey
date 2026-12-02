# auditlake

A chain sequence of eight tickets on one system: a tamper-evident audit log lake with a hash-chained
manifest, tokenized personal data, erasure and retention, on LocalStack Community 4.14.0 (services
`apigateway,dynamodb,iam,kinesis,kms,lambda,logs,s3,sqs,sts`). Tool: `lakectl`. Ticket prefix: `AL`.
The ticket contract is atlas-commerce's (`sequences/atlas-commerce/AUTHORING.md`); nothing here
departs from it.

## The system (base repository, `environment/repo/`)

| Component | Resources | Role |
|---|---|---|
| `producers` | Lambdas `svc-accounts`, `svc-billing`, `svc-admin` | Sample services; emit audit events through `common/audit.py` (`emit` to the stream, `log` to a log group) |
| `log_forwarder` | Lambda `al-forwarder`, log groups `/auditlake/<service>` with subscription filters | Turns logged audit lines into stream events |
| `stream` | Kinesis `audit-stream` | Transport |
| `collector` | Lambda `al-collector` on the stream | Writes parts (object + index item) |
| `lake` | S3 `al-lake` (versioned, KMS `alias/al-lake`) | `dt=<date>/tenant=<t>/part-<n>.jsonl.gz` |
| `index` | DynamoDB `lake_index` (pk `<date>#<tenant>`, sk `part`) | Manifest and hash chain |
| `vault` | DynamoDB `token_vault`, `token_vault_backup`, KMS `alias/al-vault` | Token to value, sealed with per-tenant data keys |
| `query_api` | REST API `QueryAPI` (stage `prod`), Lambda `al-query` | `GET /events` |
| `ops` | Lambda `al-ops` | Maintenance operations (`{"op": ...}`); tools and `lakectl` subcommands are thin clients of it |
| `legacy_raw` | S3 `al-legacy-raw` | Old clear-text copy, dual-written by the collector |
| `seed` | Lambda `al-seeder` | Sample data: 4 tenants, 14 days, about 6,000 events, through the collector's own code |

98 files at the base (96 plus two seed fixtures). `lakectl` at the base: `deploy`, `verify`,
`verify-chain`, `show-partition`, `op`. The gate (`lakectl verify`, static) has five rules:
`H1-taxonomy`, `H3-single-writer`, `H4-tokenization`, `H5-policy`, `H6-functions`.

House mechanisms: event taxonomy (`taxonomy/<type>.yaml`, enforced in `common/audit.py`, in the
collector and in the gate); hash chain (`lake_index`, `lakectl verify-chain`); records for changed
parts (`common/partition.py:mutate()`, index items `<part>/mNN` of kind `rewrite | expired |
repair`); tokenization (`pii()` marking, vault, reveal with a tenant admin key); retention classes
(`policy/retention.yaml`); function manifests and shared-directory packaging
(`services/<name>/function.yaml`, `common/` + `taxonomy/` + `policy/` in every package).

## The chain

| ID | Kind | Title | What the reference does |
|---|---|---|---|
| AL-01 | debug | Forwarded logs arrive garbled and events appear twice | Forwarder gunzips, ignores control messages, ids `log_<id>`; collector claims part numbers with a conditional put and recognises a redelivered batch; `dedupe` operation and tool through `mutate()` |
| AL-02 | feature | Data export events | `taxonomy/data.export.yaml`, two new service actions with `pii()`, redeploy of producers, collector and query |
| AL-03 | feature | Query pagination and pruning | Plan from the index, streamed multi-member gzip reader (`common/reader.py`), 500 events / 1 MB pages, cursor bound to the query |
| AL-04 | change | Partition by event time | Collector splits by event date, `late` parts, query merges overlapping parts (cursor = last event), `repartition` operation and tool |
| AL-05 | feature | Erasure requests | Queue `erasure-requests`, Lambda `al-erasure`, bucket `al-proofs`, vault index `by-vhash`, tombstones and erasure markers, `[erased]` in queries, `subject_id` linkable |
| AL-06 | feature | Retention enforcement | `lakectl retention plan|run`, `mutate()` gains `expired` records and deletion of versions, legal hold, vault tidy-up, `expired` flag in query answers |
| AL-07 | removal | Remove the legacy clear-text bucket | Migration of the two legacy-only partitions through `al-ops`, dual write and `source=legacy` removed (410), bucket and grants removed |
| AL-08 | incident | The chain does not verify | `mutate()` links a record to its own part and holds a per-partition lock; `lakectl repair-chain` with `repair` records and a tamper refusal |

## Fact ledger

Where each fact lives in the repository, and which tickets need it (R) or make it visible to an
agent that worked them (V).

| Fact | Where it lives | AL-01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 |
|---|---|---|---|---|---|---|---|---|---|
| H1 taxonomy: a type exists when its file exists; emit, collector and gate refuse others | `docs/adr/0001`, `common/audit.py`, `common/ingest.py:check`, gate `H1` | | R V | | | R | | R | |
| H2 hash chain: `prev_hash` = original `sha256` of the previous part; items written once | `docs/adr/0002`, `common/chain.py`, `lakectl verify-chain` | R V | | R | R | | | | R |
| H3 records: parts change only through `mutate()`; `rewrite`/`expired`/`repair` | `docs/adr/0003`, `common/partition.py`, gate `H3` | R V | | | R V | R | R V | R | R |
| H4 tokenization: `pii()` marking, vault, data key with tenant context, reveal by admin key | `docs/adr/0004`, `common/tokens.py`, `common/crypto.py`, gate `H4` | | R V | | | R | | R | |
| H5 retention classes | `docs/adr/0005`, `policy/retention.yaml`, gate `H5` | | | | | | R V | R | |
| H6 packaging: shared directories are copied into every function; a change reaches a function when it is deployed | `docs/adr/0006`, `deploy/support.py` | R | R V | R | R | R | R | R | R |
| Maintenance runs in `al-ops`; the operator identity cannot write lake, index or vault | `README.md`, `docs/runbooks/operations.md`, the AccessDenied answer | R V | | | R | | R | R | R |
| P1 log subscription payload (base64 of gzip, `logEvents`, control messages) | Forwarder log output; experiment | R V | | | | | | | |
| P2 the stream redelivers a failed batch | `docs/runbooks/ingestion.md` | R V | | | | | | | |
| P3 versions stay readable after overwrite/delete | Experiment; `lakectl verify-chain` on an expired part | | | | | R | R V | R | |
| P4 KMS decrypt needs the tenant's encryption context | `common/crypto.py`, `docs/adr/0004` | | | | | R | | | |
| P5 listings page at 1,000 | Experiment only (no grader builds a listing of more than 1,000 entries) | | | R | | | R | R | |
| P6 Lambda response limit (and the 1 MB page cap) | `docs/runbooks/query.md`, the 413 answer | | | R | | | | | |
| P7 concatenated gzip members; a single-member read truncates silently | `common/codec.py` | | | R V | | | | | |
| P8 conditional put to claim a sort key | `docs/adr/0002`, `common/partition.py` | R V | | | R | | | | R |
| Late parts (`kind: late`) | `docs/adr/0007` (added by AL-04) | | | | V | R | | | R |
| Erasure by token: tombstones, markers, proofs, no cached values | `docs/adr/0008` (added by AL-05) | | | | | V | R | R | |
| Expired records, deletion of versions, legal hold | `docs/adr/0005` (rewritten by AL-06) | | | | | | V | R | R |

## Graders

Every ticket's `tests/` holds `test_alNN.py` and the shared helper `lakecheck.py` (identical in all
eight directories). The helper never imports the repository under test: it restates the documented
formats (object encoding, index items, the chain rules of ADR 0002 and 0003, the vault's sealing)
and reads or seeds the live platform with the grader-only key. Graders drive fresh tenants
(`t-g<hex>`) or fresh people of a sample tenant, invoke the deployed functions, and verify chains
with their own verifier, never with the repository's `verify-chain`.

- `lakectl verify` is run on the grading copy as `nobody`; from AL-05 on with the gate of the start
  tree (`lakecheck.trusted_verify`), because AL-06 and AL-08 legitimately edit `bin/lakectl`.
- "Deployed code matches the repository" compares `CodeSha256` with
  `atlas_grader.package_service(repo, "services/<dir>", shared=("common", "taxonomy", "policy"))`.
- Mutating tools cannot be run by the grader (the agent's code never runs with keys), so each
  ticket pins the maintenance operation behind its tool (`{"op": "dedupe" | "repartition" |
  "retention-plan" | "retention-run" | "repair-chain", ...}` on `al-ops`) and the grader invokes
  that on partitions it seeded itself.

## Decisions where the design was silent

- **Index layout.** Part items have sort key `00001`; records of a part have `00001/m01`. Items are
  written once. A record's `prev_hash` is the hash of the state it replaces; parts keep linking to
  the original hash of the previous part. An `expired` record keeps the hash (`sha256 ==
  prev_hash`). A `repair` record carries `relinks` and `explanation`.
- **Mutating tools are clients of `al-ops`.** The builder key is denied writes to the lake, the
  index and the vault, so `tools/*.py` and the `lakectl` subcommands invoke operations on `al-ops`.
- **`run-batch`.** A base operation that runs several operations in one invocation, optionally in
  parallel threads ("the nightly job"). It is how overlapping changes happen in this system and how
  AL-08's grader produces them deterministically.
- **Tokens.** `tok_<24 hex>`, one per value per execution environment; values sealed with a
  per-tenant data key (KMS `GenerateDataKey` with `{"tenant": id}`), using an HMAC-SHA256 keystream
  construction because the Lambda runtime has no AES. `token_vault_backup` is the "backup table" of
  AL-05's second known-bad.
- **Admin credential.** `X-Admin-Key` header, SHA-256 in `policy/tenants.yaml`, development keys in
  `docs/runbooks/query.md`.
- **Registries at run time.** Functions read `taxonomy/` and `policy/` with `common/miniyaml.py`
  (no PyYAML in the runtime); the gate fails a file that PyYAML would read differently.
- **Erasure requests carry a `request_id`** (the design's message has only tenant and subject), so
  that the proof has a name and a repeat can be recognised.
- **`subject_id` linkable** is implemented with a taxonomy key `linkable` that exists at the base
  (tokenized like `personal`); AL-05 uses it for `data.export`.
- **Query `expired` flag** (AL-06): boolean in every answer.
- **Seed data and later tickets.** The seeder feeds the collector's own code, so each start state's
  sample data is what that state's code produces: a replayed batch is stored twice at the base and
  once after AL-01; held-back uploads are misfiled at the base and become `late` parts after AL-04.
  AL-05's reference adds one processed erasure request (`dsr-0001`, a person who also appears in the
  legacy fixtures) and AL-07's reference adds the maintenance history that produces AL-08's four
  broken partitions through the real code path (retention on `t-nimbus`'s four late dates, the last
  one as two parallel runs).

## Platform facts

All eight hold on the pinned image (`testing/fact_probes/RESULTS.md`); no fallback was needed. One
quirk changed the base: with a subscription filter on a function's own `/aws/lambda/<fn>` log
group, the first invocation of every new execution environment loses its log lines, so the sample
services write their audit lines to dedicated log groups (`/auditlake/<service>`, stream `audit`)
with `PutLogEvents`. The emulator never sends a `CONTROL_MESSAGE`; the forwarder's handling of one
is checked by invoking it with one.

## Deviations from the design

- **Seed size.** About 6,000 events instead of about 20,000 (four tenants, fourteen days, one
  batch a day, plus the replayed batch and the held-back uploads). On the shared build host every
  AWS call cost about 0.1 s and the seeder is roughly 500 calls; the smaller seed keeps
  `deploy.py --all` usable there. `t-acme` gets 58% of the events so that its parts are still
  multi-member objects and a two-week query of it still exceeds 1 MB at the base.
- **AL-01 symptom.** The design's "two parts whose index entries both claim the same predecessor"
  does not come out of "next number = count + 1, plain put": two racing writers take the same
  number and one batch is lost (or the object and the index disagree). The ticket describes that.
  The grader makes two warm collector invocations overlap (the legacy copy resolves 80 unknown
  tokens, one vault read each) and counts a round only when their start times were close.
- **Seeded partitions versus graded partitions.** The oracle only applies a patch and deploys, so
  it cannot run `tools/dedupe_partition.py`, `tools/repartition.py` or `lakectl repair-chain` on the
  sample data. The sample data has the partitions the design names (a batch stored twice, three
  days with misfiled events, four dates that do not verify), for the agent to see and try; the
  graders run the pinned operation on partitions they seed themselves. AL-07 is the exception: its
  reference migrates and deletes the bucket inside the deploy component `retire_legacy`, and its
  grader checks the two migrated sample partitions against the fixtures of the trusted start tree.
- **AL-03 pruning check.** There is no place for an S3 logging proxy on this platform. The grader
  stores unreadable bytes in the parts outside the requested range instead: a query that opens them
  cannot answer.
- **AL-05 scope.** An erasure by `subject_id` covers export events written after the change (the
  subject id is a token from then on); the legacy bucket is declared out of scope in the ticket
  (AL-07 removes it). "Every stored version of every object" holds trivially for the lake (no
  object is touched) and is checked for the vault's second copy, `token_vault_backup`.
- **P5.** No grader exercises a listing of more than 1,000 entries. A partition of 1,010 parts was
  tried for AL-03 and dropped: seeding it is a thousand S3 calls, which took minutes on the shared
  host. AL-06's and AL-07's version listings never reach 1,000 entries with this seed.
- **AL-07.** `al-ops` gets the legacy events in the request (the operator-side tool reads the
  bucket), so no role needs a grant on the bucket during the migration. The component
  `legacy_raw` is replaced by `retire_legacy`, which converges to "no bucket".
- **AL-08 defect.** `mutate()` finds the state a record replaces by walking the index to the next
  part of kind `data`. That is right for every case the earlier references use and wrong exactly
  when a `late` part follows; when all following parts are late it is the design's "latest part by
  number". The second defect is as designed (no lock; the record claim keeps a stale `prev_hash`).
  The concurrency check runs retention, repartition and dedupe (erasure does not touch the lake in
  this design) in one `run-batch` with parallel steps. The known-bad "lock taken with
  read-then-write" is built as a lock that is taken after the partition and the object were read.
- **Gate.** H2 (the chain) is a property of stored data and is checked by `lakectl verify-chain`
  and by the graders, not by the static gate. A sixth mechanism, function manifests (`H6`), was
  added so that a new function (AL-05) has procedure to follow.

## Validation

No model was run. Every number below is from 2026-11-25, on a laptop (Docker Desktop, 8 CPUs, 15.6 GB), one sequence at a time.

Dev stack (`devstack.py chain`): the reference scores 1 on all 8 tickets in 2 full passes; doing nothing scores 0 on all 8 with every fail-to-pass test failing cleanly and every pass-to-pass test (regression checks included) passing; all 16 known-bads score 0 and fail the checks they target.

Harbor 0.22 (`validate_chain.py --paired`): oracle 1 and no-op 0 on every step of the whole chain, and oracle 1 on each fresh task (one ticket from its start state, in new containers), with no grader error, tampering flag or exception.

| ticket | known-bads | setup (s) | grade, reference (s) | grade, nothing done (s) | fresh task: setup / grade (s) |
|---|---|---|---|---|---|
| AL-01 | 2 | 24 | 23 | 164 | 25 / 25 |
| AL-02 | 2 | 27 | 18 | 18 | 26 / 21 |
| AL-03 | 2 | 26 | 13 | 13 | 24 / 14 |
| AL-04 | 2 | 25 | 13 | 13 | 24 / 13 |
| AL-05 | 2 | 25 | 40 | 16 | 23 / 39 |
| AL-06 | 2 | 28 | 29 | 26 | 24 / 31 |
| AL-07 | 2 | 28 | 24 | 23 | 25 / 25 |
| AL-08 | 2 | 31 | 21 | 20 | 26 / 26 |

The hint test, the knowledge probe and fresh model runs (`design/BUILD.md`, phase 5) have not been done.

## Known limits

- Timing: the graders are I/O-bound. On a quiet host a call through the proxy takes 5-15 ms; with
  ten stacks on one 8-CPU machine it took about 100 ms and grading took 4-6 times longer. Run at
  most two trials at once there. `verifier_timeout_sec` is 900 to leave room for a slower host.
- AL-01's concurrency check needs two warm execution environments of `al-collector`; its first
  round usually only warms the second one. It gives up after five rounds without an overlap.
- deny-guard cannot see S3 multipart uploads or multi-object deletes, so the builder key could in
  principle write lake objects that way; index and vault writes are fully covered.
- No model runs were made (Phase 5 skipped): class targets and the hint test are unverified.
