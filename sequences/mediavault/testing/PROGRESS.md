# mediavault build: running notes

Brief: scratchpad `shared/BRIEF.md`. DS = `uv run -q --python 3.12 python scripts/atlas/devstack.py`.

## Status

- [x] Phase 1 probes written and run (testing/fact_probes/P1..P8.py). Holds: P2 P3(event name) P4 P5 P8.
      Not held: P1 (spaces are %20), P6 (limit is on state results, StartExecution accepts), P7 (S3 validates
      nothing; the credential proxy refuses SigV2 links signed by a role session with 403).
- [ ] Phase 2 base repo
- [ ] MV-01 .. MV-08
- [ ] chain reference / nop / known-bads / reference again
- [ ] validate_chain.py through Harbor
- [ ] README, RESULTS.md, LESSONS.md, devstack down

## Design decisions (keep in sync with README "Decisions")

Fallbacks
- P1: `mv-notify` relay Lambda (S3 -> Lambda -> `ingest-queue`) re-encodes object keys the way S3 does in
  production (quote_plus, '/' kept). MV-01 ticket says: leave the relay alone; grader checks services/notify unchanged
  and sends its own production-format events.
- P3: grader re-sends the notification message (verifier key) to `ingest-queue`.
- P6: `common/sfn.py` refuses inputs over 256 KB (`InputTooLarge`) before StartExecution.
- P7: S3 here checks no signature/expiry/header. What is real: proxy 403 for SigV2 role-signed links, and
  `response-content-type` is honoured. MV-06: base `mv-deliver` signs `original` (mv-ingest) and `thumb_small`
  (mv-legacy-thumbs) with botocore's default (SigV2) client -> 403; renditions bucket signed s3v4. Content type from a
  hard-coded map (preview stale: image/jpeg vs profile image/webp; waveform missing -> object's octet-stream).
  Original links built from the asset's own id (wrong for links / handed-over canonicals). Expiry and signed
  headers are checked on the link's query parameters (X-Amz-Expires=300, X-Amz-SignedHeaders=host).
  IAM: extra gate rule H6-key-grants (role with s3:GetObject on mv-ingest needs kms:Decrypt on the content key;
  PutObject needs kms:GenerateDataKey). mv-deliver-role lacks mv-ingest access at the base.

System
- Header `X-Tenant-Id` on every API call. Tables `assets` (PK tenant_id, SK asset_id, GSI `by-asset`), `tenants`,
  `content_index` (MV-03; PK tenant_id, SK sha256). Buckets mv-ingest (versioned+KMS), mv-renditions (versioned),
  mv-legacy-thumbs (versioned). Queue ingest-queue + ingest-dlq. Lambdas mv-presign, mv-notify, mv-probe, mv-render
  (reserved concurrency 2; machine retries TooManyRequests), mv-deliver, mv-ops (rerender; later reconcile,
  retire-kind), mv-seed. MV-05 adds mv-lifecycle.
- Profiles are flat YAML read in Lambdas by common/profiles.py (no PyYAML in the runtime); gate compares with yaml.
- Drill tags on the original object (docs/runbooks/drills.md): `mv-fail=<kind>` makes that kind's render fail,
  `mv-probe-hold=<s>` makes the probe wait after inspecting the object, `mv-render-delay=<s>` slows each render.
- Seeder Lambda writes everything directly (opaque rendition blobs), runs before the notification exists
  (component order), skips when already seeded. ~120 ready + ~40 `rendering` with ~100 KB metadata (MV-08).
- Base tenants carry quota_bytes and used_bytes (seeder computes; "nightly batch"); MV-04 makes it live.
- MV-04 known-bad "listing" is caught by a stray-object check, not a 3 s limit (listing is fast here).
- Execution names: base `render-<asset_id>`; MV-02 kind rerender `render-<asset_id>-<kind>`; MV-08 adds version.
