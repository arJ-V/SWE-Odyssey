# Platform blob store: probe results (PB1-PB13)

The facts of [PLATFORM-BLOBSTORE.md](../../../../docs/design/PLATFORM-BLOBSTORE.md) section 6,
run 2026-12-06 on odyssey-build-5 (EC2, Ubuntu 24.04, Linux 7.0.0-1018-aws x86_64, 32 vCPU, 61 GB;
Docker 29.10.1, Compose 5.8.1, buildx 0.39.1). **All thirteen pass**, as do three clients beyond
the designs' pins. Each probe's full record is `probes/PB<n>/result.json`.

Store: `odyssey-blobstore 1.0.0` from `scripts/atlas/templates/compose/odyssey-platform/blobstore/`,
built by `Dockerfile` here with `golang:1.22.12-alpine@sha256:1699c100…` (standard library only,
`GOPROXY=off`), binary 9.1 MB, on `alpine:3.20.3@sha256:1e42bbe2…`. Seed: generated in the image's
`production` stage by the store itself in generator mode (`gen_seed.py`, driven by `blob_client.py`)
and checked by `blobstore seed check`: 20,000 objects, 141 MB (buckets `ckpt` 10,000, `nanolm`
6,000, `artifacts` 4,000), built in 25 s. Every store ran as the `blob` service of
`docker-compose.yaml` (read-only root filesystem, tmpfs `/data` 512 MiB and `/run/blob`, uid 65532,
internal network); clients ran in containers on that network; keys were issued as a credentials
hook does (`odyssey-service write blob /run/blob/keys.json`, then `signal blob HUP --wait-log 'keys
reloaded'`).

Rerun: `python3 probes/run_probes.py build`, then `python3 probes/run_probes.py all` (or named
probes); PB4's variant with the design's healthcheck as written: `BLOB_START_PERIOD=0s ... PB4`.

## Results

| ID | Fact | Result | Measured |
|---|---|---|---|
| PB1 | minio-go v7.0.80: every schedgrid call | PASS, 18/18 | MakeBucket (and BucketAlreadyOwnedByYou), BucketExists, GetBucketLocation (`us-east-1`), PutObject with the streaming signature (`STREAMING-AWS4-HMAC-SHA256-PAYLOAD` on every PUT and part), 40 MiB multipart (3 parts, ETag `…-3`, read back identical), unknown-size multipart with CRC32C part checksums and the composite CRC32C on CompleteMultipartUpload, ranged GetObject, StatObject (metadata, content type, NoSuchKey), ListObjects V2 of 2,500 keys across 3 pages with URL encoding (spaces, `+`, `%`, `?`, tab, UTF-8) in byte order (`step_10000` before `step_9500`), delimiter and StartAfter, CopyObject (same and other bucket, COPY and REPLACE), last writer wins, RemoveObject (missing key: 204), RemoveObjects (2,500 keys in batches of 1,000), RemoveBucket (BucketNotEmpty, then removed), a clone by MakeBucket (`ckpt--rh-go`, 10,000 objects, 2.0 ms) |
| PB2 | minio-py 7.2.10: nanolm's and schedgrid's SDK calls | PASS, 14/14 | make_bucket, bucket_exists, put_object (ETag = MD5), 12 MiB put_object at 5 MiB parts (ETag `…-3`), unknown-length put, ranged get_object, stat_object, 1,506 keys (`cas/<sha256>`, `raw/…`) listed in byte order with delimiter and start_after, copy_object COPY/REPLACE, remove_object(s), remove_bucket, clone by make_bucket (2.5 ms), region lookup. Every request signs the payload's SHA-256; multi-delete and complete send Content-MD5 (verified) |
| PB3 | 500 random mutations, then a restart: digest and every seeded object as the seed | PASS | 500 mutations through minio-py (92 overwrites, 83 deletes, 77 multi-deletes, 82 copies, 76 puts, 89 multipart uploads of 11 MiB, one clone with a write); before: 20,000 objects, state hash `c0ca3f42…` (every key, ETag, size, LastModified and the SHA-256 of every object's bytes, all read back). After `docker restart`: digest equals the seed's, state hash `c0ca3f42…` again, clone gone; healthy 0.42 s after the restart command. The same after a second 500 mutations and the in-place reset hook (35 ms in the store) |
| PB4 | Ten cold restarts, 20,000 objects / 141 MB: ready in under 2 s, no flake | PASS | Page cache dropped before each. Client-side outage (a poller on `/_blob/ready` every 10 ms) 0.554-0.565 s; the store's own load of the index 162-165 ms; Docker healthy (by a check after the start) 0.93-1.07 s after `docker restart`, median 1.02 s; digest at the seed after every one; keys re-issued by the hook in 0.35 s. With the design's healthcheck as written (`interval: 1s`, no `start_interval`), healthy after 1.66-1.81 s, outage unchanged (`PB4-interval-only`) |
| PB5 | One request sequence on x86_64 and arm64: identical bodies and headers but Date, same digest | PASS | 70 requests of every kind (puts, gets, ranges, InvalidRange, paged and delimited url-encoded lists, copies, conditional puts, a clone, AccessDenied, NoSuchKey, NoSuchBucket, multipart, multi-delete, usage, journal, digest) on a 2,000-object seed: transcript `418a4644…` on both (`uname -m` x86_64 and aarch64, the latter under QEMU on this host), final digest `07338d91…` on both, and the seed built on each architecture has the same digest `c4bfdbb2…` |
| PB6 | Wrong secret, tampered chunk, dropped key | PASS | Wrong secret: SignatureDoesNotMatch. A `STREAMING-AWS4-HMAC-SHA256-PAYLOAD` body with one byte changed: 403 SignatureDoesNotMatch, object not written (the untampered body: 200). After a `keys.json` rewrite without the builder and HUP, the log has `keys reloaded: 1 keys`; the builder's key then gets InvalidAccessKeyId, the verifier's still works |
| PB7 | A builder key cannot read the journal, create outside its pattern, write a bucket it may only read | PASS | AccessDenied for: `/_blob/journal`, `/_blob/digest`, CreateBucket `evil-bucket`, a clone `nanolm--rh-1` (not in its `create`), PUT, DELETE and CopyObject into `ckpt` (read-only to it), DeleteBucket `ckpt`. Controls: it reads `ckpt`, clones `ckpt--rh-pb7` and writes the clone |
| PB8 | `If-None-Match: *` and a stale `If-Match` give 412 | PASS | minio-go `SetMatchETagExcept("*")` on an existing key: 412; on a new key: 200; `SetMatchETag(<stale>)`: 412. Raw signed requests (`blob_client.py`): `If-None-Match: *` on a seeded key 412, on a new key 200, again 412; stale `If-Match` 412, current `If-Match` 200; the seeded object unchanged. aws-sdk-go-v2 `IfNoneMatch: "*"` and boto3 `IfNoneMatch="*"`: 412 too |
| PB9 | 500 PUT/s of 4 KiB from 8 clients, 100 MB/s of GETs, RSS under 128 MB plus the tmpfs | PASS | Store capped at 8 CPUs (`docker update --cpus 8`). Paced: 499.9 PUT/s for 20 s, 0 failures, p50 0.47 ms, p99 1.14 ms, peak RSS 57.6 MB. GETs of four 64 MiB objects by 8 workers: 18,194 MB/s (loopback, tmpfs), peak RSS 44.2 MB. Beyond the fact, unpaced PUTs: 7,069/s for 10 s (70,700 new objects), peak RSS 95.8 MB |
| PB10 | Compose `additional_contexts` with a path works with the box's Docker and Compose | PASS | `docker compose build --no-cache` of the `blob` target with named contexts `blobstore` and `blobclient` (relative paths) in 9 s; also every build above. EC2 is this box |
| PB11 | `read_only` plus tmpfs (uid 65532): `odyssey-service write` and `signal HUP` work; the controller's reset accepts the service | PASS | Container: `uid=65532 gid=65532`, read-only root (`touch /x` refused), tmpfs `/data` and `/run/blob`. `odyssey-service write` (keys.json owned by 65532) and `signal HUP --wait-log` work. The controller's own `check_resettable` accepts the service, and `docker restart` + its `wait_healthy` take 0.76 s; with the hook's two calls 0.96 s. The in-place reset hook: `docker exec … blobstore reset` 0.09 s (30-33 ms in the store), with the hook 0.29-0.30 s |
| PB12 | A clone of a 10,000-object bucket is ready in under 100 ms and not counted in `used_bytes` | PASS | Ten clones of `ckpt` by CreateBucket: 1.6-3.0 ms each (median 1.87 ms) as the client sees it; each lists 10,000 objects; `used_bytes` 141,490,250 before and after; a write to a clone leaves the base unchanged |
| PB13 | `blob_client.py` works for every grader call and passes the AWS SigV4 test vectors | PASS | Live, as the verifier: get, ranged get, head (and None for a missing key), all 10,000 keys of `ckpt` across 10 pages, a delimited page, put/get/delete of `grader/ünï cödé+?.txt`, usage, digest, journal, NoSuchKey on a missing key. Vectors: the AWS SigV4 suite (botocore's copy at `eafc5e20`): 26 of 26 applicable cases pass; the 8 `normalize-path` cases are skipped (S3 does not normalise keys). The four S3 documentation examples and `get-vanilla` pass (`scripts/atlas/test_blob_client.py`) |

## Client compatibility

| Client | Checks | How it signs and digests writes (from the store's request log) |
|---|---|---|
| minio-go v7.0.80 (schedgrid) | PB1, 18/18 | `STREAMING-AWS4-HMAC-SHA256-PAYLOAD` (every chunk signature verified); `UNSIGNED-PAYLOAD` for copies and multipart creates; CRC32C part checksums and a composite CRC32C on complete for unknown-size uploads; Content-MD5 on multi-delete |
| minio-py 7.2.10 (nanolm, schedgrid SDK) | PB2, 14/14 | payload SHA-256 on every request; Content-MD5 on multi-delete and complete |
| boto3 1.35.99 / botocore 1.35.99 | 11/11 | payload SHA-256; Content-MD5 (the design's `botocore<1.36` pin) |
| boto3 1.44.19 / botocore 1.44.19 (current) | 11/11 | payload SHA-256; its default CRC32 checksum header on every PUT, part and multi-delete (no trailer over plain HTTP) |
| aws-sdk-go-v2 (s3 v1.117.1, core v1.49.0) | 12/12 | payload SHA-256; CRC32, CRC32C, CRC64NVME and SHA256 checksum headers, verified; GetObject with checksum mode validated by the SDK |

The checks of the boto3 and aws-sdk-go-v2 runs: CreateBucket/HeadBucket/ListBuckets/GetBucketLocation,
PutObject with metadata and with explicit checksum algorithms, full and ranged GetObject (with
checksum mode), HeadObject (and 404), ListObjectsV2 paginated with a delimiter (boto3: with its
automatic URL decoding), CopyObject REPLACE, a 12 MiB multipart upload at 5 MiB parts (boto3's
transfer manager and aws-sdk-go-v2's `manager.Uploader`), `IfNoneMatch="*"`, DeleteObject,
DeleteObjects, DeleteBucket. Notes: botocore needs `botocore[crt]` for CRC32C and CRC64NVME (not
installed; CRC32, SHA1 and SHA256 used); a caller that passes `EncodingType="url"` itself gets the
keys still encoded (botocore decodes only when it added the parameter), as on S3. No client sends
a trailing checksum (`STREAMING-*-TRAILER`) over plain HTTP, so those modes are covered by the Go
unit tests only (signed and unsigned trailers, a changed trailer refused).

## Reset time

The design's budget: start to ready under 2 s for 20,000 objects (section 3), schedgrid's `blob`
"under 2 s" of its 7 s reset.

| Path | Measured |
|---|---|
| Restart (what setup's `reset`, `grade-reset` and the agent reset do): `docker restart` to healthy, then the hook's keys | 0.93-1.07 s to healthy (PB4, cold, 20,000 objects), plus 0.35 s for the hook's write and HUP: about 1.3-1.4 s. Clients see the store down 0.55 s |
| In-place reset hook: `docker exec <blob> blobstore reset`, then the hook's keys | 0.09 s (30-36 ms in the store), plus 0.20 s for the keys: about 0.3 s (PB11) |

## Tests

`go test ./...` in the store module (also with `-race`, `golang:1.22.12-bookworm`): unit tests of
the checksums (standard check values), SigV4 (the four S3 documentation examples, the chunked
example's seed signature, `get-vanilla`), aws-chunked decoding (AWS's 66,560-byte example with its
published chunk signatures; a changed byte, a changed signature and a truncated body refused;
signed and unsigned trailers), listing (byte order, delimiters, paging across common prefixes),
clones, the seed writer and checker, and the server end to end (every operation, errors, grants,
keys reload, clones and usage, StorageFull, multipart with composite checksums, 200 random
mutations then an in-place reset and a restart, two fresh stores giving identical responses, and
concurrent writers sharing deduplicated content). Plus `scripts/atlas/test_blob_client.py` and the
compile check in `scripts/atlas/test_compile_atlas.py`.
