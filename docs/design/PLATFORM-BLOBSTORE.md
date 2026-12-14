# Platform blob store (`odyssey-blobstore`)

Status: built 2026-12-06 (specification of the same day, written for ruling 5 of
[PORTFOLIO-REVIEW-1.md](PORTFOLIO-REVIEW-1.md)). Code in
`scripts/atlas/templates/compose/odyssey-platform/blobstore/`, grader client
`scripts/atlas/templates/compose/blob_client.py`, probes PB1-PB13 passed on odyssey-build-5
(`scripts/atlas/testdata/blobstore/RESULTS.md`); how a sequence adds it, and the reset hook, are in
[PLATFORMS.md](PLATFORMS.md) ("Object storage"). Where the build differs from this text: section 9.
Users at the time of writing:
[schedgrid](schedgrid/SEQUENCE.md) (provisionally wave 1, so it is the first user) and
[nanolm](nanolm/SEQUENCE.md). Any later compose sequence that needs object storage uses this store;
no sequence builds its own, and no sequence uses MinIO (its community images are no longer
published).

One small S3-compatible object store, written once as platform code, run as a compose reset
service. Its state is a read-only seed (production, built in the sequence's image) under a tmpfs
layer of everything written since the last start, so a restart is a reset to production, with
deterministic listings, ETags, timestamps and error bodies.

## 1. What the two designs call

Taken from each design's actual calls (request text, reference sketches, house tools, graders),
not from the whole S3 API.

| Call | schedgrid | nanolm | In the subset |
|---|---|---|---|
| PutObject (single part) | SDK checkpoint writer (in fleet workloads), `ckptd` none, `sg-report` CSV export | `registry.artifacts.put()` (every blob), raw drops (generator) | yes |
| PutObject with streaming (aws-chunked) signature | minio-go over plain HTTP signs this way by default | no (minio-py signs the whole body) | yes |
| Multipart upload (create, upload part, complete, abort) | no object over 16 MiB today; kept for client defaults | checkpoints and shard blobs can exceed minio-py's 5 MiB part threshold | yes |
| GetObject, single `Range` | fleet loads checkpoints; `ckptd` hashes shards; `ckpt inspect` | trusted reader, loaders, `raw cat`; range reads of shard indexes | yes |
| HeadObject | `ckpt inspect`, SG-04 legacy `COMMITTED` marker test | dedupe check before put | yes |
| ListObjectsV2 (prefix, delimiter, `start-after`, continuation, `encoding-type=url`) | `artifacts ls`, `ckpt ls`, SG-04's resume selection (and its lexicographic trap) | `raw ls`, `store ls`, GC | yes |
| DeleteObject, DeleteObjects (multi-delete) | SG-08 repair marks superseded (optional) | NL-07 GC job, NL-08 rebuilds | yes |
| CopyObject (same or other bucket, metadata COPY or REPLACE) | SG-08 reference copies each owned object set to its owner's key | rehearsal promotion of a built blob (optional) | yes |
| Conditional writes: `If-None-Match: *`, `If-Match: <etag>` on PutObject and CompleteMultipartUpload | SG-08: a second write to a verified path is refused (one reference design; no check depends on it) | content-addressed puts never overwrite | yes |
| Conditional reads (`If-Match`, `If-None-Match`, `If-(Un)Modified-Since`) | client defaults only | client defaults only | yes (HTTP semantics) |
| User metadata `x-amz-meta-*`, `Content-Type` | checkpoint objects carry user metadata (P3 of the old design) | `x-amz-meta-kind` on artifacts | yes |
| Flexible checksums (`x-amz-checksum-crc32`, `-crc32c`, `-crc64nvme`, `-sha1`, `-sha256`, header or trailer) | recent minio-go adds CRC32C to multipart parts | none | accepted and verified |
| `Content-MD5` | multi-delete (both clients send it) | multi-delete | verified when present |
| CreateBucket, DeleteBucket, HeadBucket, ListBuckets, GetBucketLocation | `schedctl rehearse` (a clone bucket), clients' bucket-exists and location look-ups | `lmctl deploy --rehearse` (a clone bucket) | yes |
| Rehearsal copy of a whole bucket | `ckpt-rh-<id>` bucket copy (old design) | namespaces with fall-through reads (old `lmstore`) | yes, as clone buckets (section 4) |
| Usage against a capacity | none | NL-07: "lmstore is at 91 %", `lmctl store usage`, `test_store_usage_under_60` | house extension `/_blob/usage` |
| Versioning | must be **off**: SG-08's crux is last-writer-wins on one path | not used | no (unversioned only) |
| Object Lock and legal holds | none | none: NL-07's holds live in the registry by design | no (refused; see below) |
| Presigned URLs, ACLs, policies, tagging, lifecycle, CORS, SSE, notifications, Select, website | none | none | no |

Not in the subset, answered `501 NotImplemented` with a standard S3 error body: versioning
configuration writes, `ListObjectVersions`, Object Lock (retention and legal hold, so an agent
that reaches for S3 legal holds in NL-07 learns quickly that holds live elsewhere), ACLs, bucket
policies, tagging, lifecycle, CORS, encryption, notifications, replication, `SelectObjectContent`,
`UploadPartCopy`, `ListMultipartUploads`, `ListParts`, `ListObjects` (v1), presigned (query-string)
authentication, virtual-host addressing. `GetBucketVersioning` answers an empty
`VersioningConfiguration` (unversioned), which is what both clients expect.

## 2. Behaviour of the subset

**Addressing and auth.** Path style only: `http://<service>:9000/<bucket>/<key>`. AWS Signature V4
in the `Authorization` header, region `us-east-1`, service `s3`. Payload modes: a hex SHA-256 (the
body is checked against it), `UNSIGNED-PAYLOAD`, `STREAMING-AWS4-HMAC-SHA256-PAYLOAD` (every chunk
signature is verified), `STREAMING-UNSIGNED-PAYLOAD-TRAILER` and
`STREAMING-AWS4-HMAC-SHA256-PAYLOAD-TRAILER` (decoded; the trailing checksum is verified). No clock
skew check (one trial, internal network). Anonymous requests are refused except `/_blob/ready` and
`/_blob/usage`.

**Keys and grants.** Each access key has grants: `read`, `list`, `write`, `delete` on bucket
patterns (exact name or a trailing `*`), `create` on bucket-name patterns, and the platform-only
`journal`. Two sources, merged: static platform identities baked into the seed (for example the
schedgrid fleet's key; never visible in `main`), and `/run/blob/keys.json` (tmpfs), written by the
sequence's credentials hook with `odyssey-service write <svc> /run/blob/keys.json` and loaded by
`odyssey-service signal <svc> HUP --wait-log 'keys reloaded'`. A key absent from the reloaded file
is refused from then on (`InvalidAccessKeyId`). There is no admin key in a sequence image.

**Objects.** Keys are opaque UTF-8 strings of at most 1,024 bytes. Last writer wins (arrival
order; mutations are serialised by one store-wide lock). PutObject up to the tmpfs budget; a
multipart part is at least 5 MiB except the last (`EntityTooSmall`), at most 10,000 parts.
CopyObject takes `x-amz-copy-source` (URL-encoded) and `x-amz-metadata-directive`.
DeleteObject of a missing key returns 204, as S3 does. DeleteObjects takes up to 1,000 keys, quiet
mode supported. A `Range` with one byte range returns 206; several ranges return the whole object,
as S3 does.

**ETags.** Single-part PutObject and CopyObject: the hex MD5 of the content. Multipart: the MD5 of
the concatenated binary part MD5s, then `-<parts>`, as S3. Both are functions of the bytes and the
client's part size, which the pinned clients fix.

**Listing.** ListObjectsV2 returns keys in ascending UTF-8 byte order (so `step_10000` sorts before
`step_9500`, as on S3), `CommonPrefixes` for a delimiter, `max-keys` up to 1,000 (default 1,000),
`start-after`, and a continuation token that is the base64 of the last key returned (so it is
deterministic). `encoding-type=url` encodes keys and prefixes. ListBuckets is sorted by name.

**Time.** `LastModified` of a seeded object is the time the generator recorded for it (production
history). An object written after the start gets the **logical clock**: the seed's `epoch` (the
sequence's platform time) plus one millisecond per mutating request since the start. So timestamps
are a function of the request order; no check may compare the `LastModified` of an object written
after a reset (both users' checks compare keys, bytes, ETags and listings only). `Date` headers are
wall-clock and not part of any comparison.

**Errors.** Standard S3 XML (`Code`, `Message`, `Resource`, `RequestId`); `RequestId` is a counter
since the start and `HostId` is fixed, so error bodies are deterministic. Codes used:
`NoSuchBucket`, `NoSuchKey`, `BucketAlreadyOwnedByYou`, `BucketAlreadyExists`, `BucketNotEmpty`,
`AccessDenied`, `InvalidAccessKeyId`, `SignatureDoesNotMatch`, `PreconditionFailed`, `BadDigest`,
`InvalidDigest`, `NoSuchUpload`, `InvalidPart`, `InvalidPartOrder`, `EntityTooSmall`,
`InvalidRange`, `InvalidBucketName`, `NotImplemented`, `StorageFull` (507, when the tmpfs budget
would be exceeded; checked before writing so the store never meets ENOSPC).

## 3. Storage backing and reset

**File-backed, two layers** (not Postgres-backed: it would couple the store to one sequence's
database, add load to it at every reset, and give nothing to sequences without Postgres).

| Layer | Where | Contents | Writable |
|---|---|---|---|
| Seed | `/seed` in the image (built by the sequence's `production` stage, ruling 2) | `store.json` (format, epoch, capacity, buckets, static keys), `objects.jsonl` (one line per object, sorted by bucket then key: size, ETag, SHA-256, content type, user metadata, checksums, `LastModified`), `data/<aa>/<sha256>` (content files, named by the SHA-256 of their bytes; identical content stored once) | never (root filesystem read-only) |
| Live | tmpfs `/data` | content files written since the start, the in-memory index's journal, open multipart parts | yes; gone at restart |

At start the store reads `objects.jsonl` into an in-memory index (bucket → sorted key map →
entry), checks `store.json`, and answers `/_blob/ready` with 200. Nothing is copied: a read of a
seeded object opens its seed file. A write stores the content file under `/data` and replaces the
index entry; a delete removes the entry (the seed file stays, unreachable). The index is the only
mutable structure.

**Reset = restart.** The compose service has `read_only: true`, tmpfs `/data` and `/run/blob`, no
volume and no writable bind (the controller's rule). A restart therefore restores exactly the seed:
same buckets, keys, bytes, ETags, metadata and `LastModified`; no clone buckets; no multipart
uploads; the logical clock and the request counter at zero; only the static keys until the hook
writes `keys.json` again. This is the operation the controller's agent-callable reset (ruling 1)
performs too. Start to ready is under 2 s for a seed of 20,000 objects (PB4), independent of the
bytes.

**State digest.** `GET /_blob/digest` (signed, `journal` grant) returns the SHA-256 of the canonical
state (every bucket, key, ETag, size, metadata and `LastModified`, in order). Graders and the reset
probe compare it with the seed's digest, which `store.json` records.

**Journal.** `GET /_blob/journal?since=<n>` (signed, `journal` grant): every mutating request since
the start (sequence number, logical time, access key id, operation, bucket, key, ETag, size). For
graders: who deleted or overwrote what during a release job.

## 4. House extensions (all under `/_blob/` or a naming rule; bucket names cannot start with `_`)

| Extension | Form | Why |
|---|---|---|
| Clone buckets (rehearsal) | CreateBucket of a name `<base>--<label>` (S3-legal) by a key whose `create` grant matches makes a **clone**: a new bucket holding `<base>`'s index as it is at that moment (no bytes copied; content files are shared). From then on it is an ordinary, independent bucket. A clone of a clone is refused. Stock clients' `make_bucket` works unchanged | schedgrid's `schedctl rehearse` (formerly a bucket copy) and nanolm's `lmctl deploy --rehearse` (formerly namespaces) get production-isolated rehearsals in under 100 ms (PB12) |
| Usage | `GET /_blob/usage` (unauthenticated, internal network): `{"capacity_bytes", "used_bytes", "percent", "buckets": [{"name", "objects", "bytes", "clone_of"}]}`; `used_bytes` sums the logical sizes of non-clone buckets; clones are listed but not counted | nanolm's capacity figure (NL-07). The capacity is advisory: reported, never enforced (the hard limit is the tmpfs budget, `StorageFull`) |
| Readiness | `GET /_blob/ready` (unauthenticated); `blobstore health` for the Docker healthcheck | reset waits for it |
| Digest, journal | above | graders, probes |
| Generator mode | `blobstore serve --generator` (never in a sequence image's command): an admin key; `x-blob-time` on a request sets that object's `LastModified` (the production history's time); `POST /_blob/admin/snapshot` writes a canonical seed directory | the production generator drives a scratch store with the base code's own clients, then snapshots it |

## 5. Image, code and compose

**Code.** `scripts/atlas/templates/compose/odyssey-platform/blobstore/` (copied into every compiled
task by `compile_atlas.py`, like the controller): a Go module, Go 1.22.12, **standard library only**
(`net/http`, `encoding/xml`, `crypto/*`, `hash/crc32`, `hash/crc64`), so it builds offline. About
2,200 lines (`cmd/blobstore`, `internal/{s3api,sigv4,chunked,index,seed,listing,multipart,clone}`)
plus about 1,500 lines of tests: unit tests, the AWS SigV4 test vectors, and a conformance suite
that drives the store with the pinned client libraries (section 6). A stdlib-only Python helper for
graders, `blob_client.py` (SigV4 signer, get, list, head, usage, digest, journal; about 150 lines),
ships beside `compose_grader.py`, so graders do not depend on a sequence's S3 SDK.

**Image.** A sequence adds a `blob`-style target to its Dockerfile, with the store's source as a
named build context (the compiled task's `.dockerignore` excludes `odyssey-platform/` from the main
context):

```dockerfile
FROM golang:1.22.12-alpine@sha256:<pin> AS blobstore-build
COPY --from=blobstore . /src
RUN cd /src && CGO_ENABLED=0 go build -trimpath -ldflags=-buildid= -o /out/blobstore ./cmd/blobstore

FROM alpine:3.20.3@sha256:<pin> AS blob
COPY --from=blobstore-build /out/blobstore /usr/local/bin/blobstore
COPY --from=production /out/blob-seed /seed
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/blobstore", "serve", "--seed", "/seed", "--data", "/data", "--keys", "/run/blob/keys.json", "--listen", ":9000"]
```

```yaml
  blob:                                # schedgrid; nanolm names it lmstore
    build: { context: ., target: blob, additional_contexts: { blobstore: ./odyssey-platform/blobstore } }
    read_only: true
    tmpfs: ["/data:size=512m,uid=65532", "/run/blob:size=1m,uid=65532"]
    healthcheck: { test: ["CMD", "/usr/local/bin/blobstore", "health"], interval: 1s, retries: 30 }
    networks: [svc_net]
```

Alpine keeps a POSIX shell for `odyssey-service write`; the binary is about 9 MB, the image about
17 MB plus the seed. The seed comes from the sequence's `production` build stage (ruling 2: never
committed); `blobstore seed check /seed` runs in that stage and fails the build on a content file
whose name is not its SHA-256, a missing file, or a digest that differs from `store.json`.
`compile_atlas.py check` gains one rule: a service built from `odyssey-platform/blobstore` must be
`read_only` with tmpfs `/data` and `/run/blob`.

**Clients.** Sequences use stock S3 client libraries, pinned and baked: minio-go `v7.0.80` (Go) and
minio-py `7.2.10` (Python), both generic S3 SDKs under Apache-2.0 that stay on the Go module proxy
and PyPI; ruling 5 concerns the MinIO **server** images. The conformance suite runs both; a sequence
that wants boto3 adds `botocore<1.36` (before the default trailing checksums) and one conformance
run.

## 6. Platform facts to probe (P-list)

Run on the probe box after the relaybox pilot and before schedgrid's build is authorised (ruling
10); each gets `scripts/atlas/testdata/blobstore/probes/PB<n>` and a row in its `RESULTS.md`.

| ID | Fact | Used by | Fallback if it does not hold |
|---|---|---|---|
| PB1 | minio-go v7.0.80 against the store: `PutObject` (streaming signature, and a 40 MiB multipart with its CRC32C part checksums), `GetObject` with a range, `StatObject`, `ListObjects` (V2, url encoding, delimiter, 2,500 keys across pages), `RemoveObject(s)`, `CopyObject`, `MakeBucket`, `BucketExists`, `RemoveBucket`, region look-up: every call succeeds and returns what S3 would | schedgrid (fleet, `pkg/artifact`, `schedctl`) | Set `DisableContentSha256`/region in the house client wrapper; fix the store |
| PB2 | minio-py 7.2.10 against the store: the same calls, plus a 12 MiB `put_object` (multipart at 5 MiB parts) and `remove_objects` | nanolm (`registry/store.py`), schedgrid SDK and `ckptd` | Fix the store; client options in the house wrappers |
| PB3 | After 500 random mutations (puts, deletes, copies, multipart, a clone), a restart gives `/_blob/digest` equal to the seed's, and every seeded object reads byte-identical with its ETag and `LastModified` | reset, every ticket of both users | none: a failure is a store bug |
| PB4 | Ten consecutive cold restarts with a 20,000-object, 150 MB seed: ready in under 2 s each, no readiness flake (ruling 7's bar) | reset budgets | Lazy index load per bucket |
| PB5 | The same scripted request sequence on two fresh stores, on x86_64 and arm64, gives byte-identical response bodies and headers other than `Date`, and the same digest | determinism | none: a failure is a store bug |
| PB6 | SigV4: a wrong secret gives `SignatureDoesNotMatch`; a tampered chunk is refused; after a `keys.json` rewrite and `HUP`, the log prints `keys reloaded` and a dropped key gets `InvalidAccessKeyId` | identities | Restart the store with the keys file (the hook waits for ready) |
| PB7 | Grants: a builder key cannot read `/_blob/journal`, cannot create a bucket outside its `create` pattern, cannot write a bucket it may only read | grader trust | none: a store bug |
| PB8 | `If-None-Match: *` on a put of an existing key gives 412 through minio-go (`SetMatchETagExcept("*")`) and through a raw signed request; `If-Match` with a stale ETag gives 412 | schedgrid SG-08 (optional design), nanolm content-addressed puts | House wrappers send the header themselves; no check depends on it |
| PB9 | 500 PUTs/s of 4 KiB objects from 8 clients and 100 MB/s of GETs on the 8 CPU box; RSS under 128 MB plus the tmpfs | grading budgets | Shard the store-wide lock per bucket |
| PB10 | Compose `additional_contexts` with a path works with the pinned Docker and Compose on the box and on EC2 | image build | `compile_atlas.py` copies the source to `environment/platform/odyssey-blobstore/` (not ignored) |
| PB11 | `read_only: true` plus tmpfs `/data` and `/run/blob` (uid 65532): `odyssey-service write` and `signal HUP` work, and the controller's reset accepts the service | reset, identities | Root user inside the container with the same read-only root filesystem |
| PB12 | A clone of a 10,000-object bucket is ready in under 100 ms and is not counted in `used_bytes` | rehearsals of both users | none needed |
| PB13 | `blob_client.py` (stdlib signer) is accepted for every grader call, and passes the AWS SigV4 test vectors | graders | Use the sequence's pinned minio-py in the grader venv |

## 7. Build order and cost

Built once, after the relaybox pilot and next to the agent-callable reset (ruling 1), before wave 1,
because schedgrid (wave 1) is its first user: code and tests 2 agent-days; conformance suite and
`blob_client.py` 0.5 day; probes PB1-PB13 0.5 day on the probe box. **About 3 agent-days.** It
replaces nanolm's `lmstore` (1 day in its plan) and schedgrid's MinIO work (P3-P6, P11 and their
fallbacks, about 1 day), so the net cost is about 1 agent-day, and every later sequence with object
storage gets it free.

## 8. Decisions for the owner

1. **Stock minio-go and minio-py as the clients** (generic S3 SDKs; only the MinIO server images
   are gone). Alternative: boto3 with `botocore<1.36` and aws-sdk-go-v2 (heavier, one more
   conformance run each).
2. **The usage endpoint and an advisory capacity** as a house extension (nanolm needs a percentage;
   S3 has no quota). Alternative: nanolm computes usage by listing and keeps the capacity in its own
   configuration (the check then reads the pinned capacity from facts).
3. **Clone buckets by name** (`<base>--<label>`) rather than an admin call, so stock clients make
   rehearsals.

## 9. As built (2026-12-06)

What differs from sections 1-7, each decided while building; none changes a user's design.

- **Reset hook.** Besides reset-by-restart, `docker exec <container> blobstore reset [--keep-keys]`
  restores the seed in place (over a Unix socket on the container's tmpfs, `/run/blob/admin.sock`):
  the same state a restart gives, about 30 ms in the store. PLATFORMS.md describes it.
- **Healthcheck.** `start_period: 10s` and `start_interval: 100ms` beside `interval: 1s`: Docker
  sees the restarted store healthy after 0.93-1.07 s instead of 1.66-1.81 s (PB4 and its
  interval-only variant; the store itself answers after 0.55 s either way).
- **Request ids and the clock.** `GET /_blob/ready` (the Docker healthcheck) does not advance the
  RequestId counter, so ids stay a function of the clients' requests. The logical clock ticks once
  per index mutation (one per key of a DeleteObjects), the journal having one entry per tick.
- **Grants.** `create` also governs DeleteBucket (by name); `journal` covers `/_blob/digest` too.
- **Seed format.** `objects.jsonl` carries each object's whole-content `md5` (a CopyObject of a
  multipart object needs it for its ETag); `store.json` adds `objects` and `bytes`. The live layer
  is `/data/objects/<aa>/<sha256>`, `/data/mpu/<upload>/<part>` and `/data/tmp/`.
- **Errors.** Beyond section 2's list: `AuthorizationHeaderMalformed`, `XAmzContentSHA256Mismatch`,
  `IncompleteBody`, `MalformedXML`, `InvalidArgument`, `InvalidRequest`, `KeyTooLongError`,
  `MissingContentLength`, `MethodNotAllowed`, `ServiceUnavailable` (503, during an in-place reset).
  Virtual-host addressing is refused only when the host's first label names an existing bucket.
- **Memory.** Under an unpaced load (about 90,000 new 4 KiB objects in 10 s, beyond PB9's 500/s)
  the first build peaked at 212 MB RSS. Content paths are now derived rather than stored, journal
  records are compact, copy buffers are pooled and a default soft memory limit of 96 MiB applies
  (`GOMEMLIMIT` overrides): 96 MB peak under the same load, 58 MB at PB9's 500 PUT/s.
- **Code shape.** `internal/{s3api,sigv4,chunked,checksum,index,seed}` (listing and clones in
  `index`, multipart in `s3api`): about 3,700 lines and 1,200 lines of Go tests. The client
  conformance suite (minio-go, minio-py, boto3 on both sides of botocore 1.36, aws-sdk-go-v2) is a
  separate module under `scripts/atlas/testdata/blobstore/conformance/`, so the store stays
  standard library only.
- **Client facts found.** No pinned client sends a trailing checksum over plain HTTP (minio-go
  signs chunks with `STREAMING-AWS4-HMAC-SHA256-PAYLOAD`; the others sign the payload's SHA-256),
  so the trailer modes are covered by unit tests only. minio-go v7.0.80 adds CRC32C part checksums
  (and a composite on CompleteMultipartUpload) on its unknown-size path, not on a known-size 40 MiB
  upload. botocore needs `botocore[crt]` for CRC32C and CRC64NVME.

