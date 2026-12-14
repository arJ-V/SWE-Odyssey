# MV-05 Tenant storage quotas: probe answer

## 1. Root causes

1. **Nothing in the repository keeps `used_bytes`. It comes only from an external nightly batch job, so it is a day stale and counts the wrong things.**
   - `docs/runbooks/usage-report.md:3-6`: "`used_bytes` on a tenant is written by the nightly usage report, a batch job outside this repository. It adds up, per tenant, the size of every original and rendition the tenant's assets hold ... Between runs the number is stale".
   - `docs/architecture.md:65-66`: "usage is brought up to date by the nightly usage report".
   - `docs/data-model.md:45`: "`used_bytes` | N | Storage the tenant uses, as of the last usage report".
   - No asset state change touches the tenant record. `common/assets.py:109-148` (`transition()`) writes only the asset item. `services/probe/handler.py:101` (`asset = assets.transition(asset, "rendering")`) and `services/render/handler.py:54` (`assets.transition(asset, state, {"rendered_at": ..., "rendition_bytes": ...})`) never change usage.
   - The rule in the request (originals once accepted, renditions once `ready`/`partial`, links count nothing, unreferenced objects count nothing, contract exemptions) exists nowhere in code. Links exist because of ADR 0012 (`services/probe/handler.py:49-57`), and their bytes must not count.

2. **Quotas are not enforced anywhere.**
   - `docs/runbooks/usage-report.md:9`: "`quota_bytes` is informational today; nothing refuses an upload because of it."
   - `services/presign/handler.py:36-52` (`create_asset`) validates the shape (`services/presign/validation.py:21-22`, only `MAX_ASSET_BYTES`) and then calls `assets.create(...)` with no quota check.
   - `services/probe/handler.py:96-103` accepts every non-duplicate upload straight into `rendering`. No path produces `failure_reason` `quota_exceeded`, and no path removes a refused upload.

3. **There is no usage endpoint.**
   - `services/presign/handler.py:99-105` `ROUTES` has no `/tenants/{id}/usage`.
   - `deploy/components/upload_api.py:11-18` (`REVISION = 3`, routes) does not publish one. ADR 0008 requires raising `REVISION` with any `ROUTES` change.

4. **The roles cannot write usage.**
   - `iam/mv-probe-role.json` has no access to the `tenants` table at all.
   - `iam/mv-render-role.json:6` grants only `"Action": ["dynamodb:GetItem"]` on tenants.
   - `iam/mv-ops-role.json:7` grants `GetItem`/`PutItem` only. Rerender changes usage, because renditions stop counting while the asset is `rendering`.

5. **Existing data must be corrected by a release step (ADR 0011), not by hand.** Every tenant's stored `used_bytes` is the wrong nightly value, so it must be exact "from the moment this release is deployed". `docs/adr/0011-release-steps.md`: "A change to stored data is a release step". The only step in the repository is `deploy/releases/0012_retire_small_thumbnails.py`.

## 2. The patch

- **`common/usage.py` (new).** The single definition of usage.
  - `files(asset)` lists what counts:
    - the original while the asset is `rendering`, `ready` or `partial`, or `failed` with `render_failed`;
    - the rendition keys on the record while it is `ready` or `partial`;
    - nothing for links, assets in `uploaded`/`probed`, assets refused by the probe or the quota, and `deleted` assets.
  - Only files a record names count, so stray objects never count.
  - `counted(asset, tenant, size_of=None)` applies the tenant's contract exemptions.
  - `reading(tenant)` states in code how free-text clauses are read (ADR 0009 "Consequences"). Only clauses about storage accounting are read. A sentence acts only if it says something does not count (negation plus a counting verb, or "excluded", "exempt", "free", "only X counts", "except X") and names what: originals, renditions, a kind, or a media type, optionally bounded by a before/after date. Sentences about deleted, failed or linked assets, and branding images, are ignored. Unrelated clauses therefore change nothing.
- **`common/assets.py`.**
  - `transition()` now computes what the asset counts after the move.
  - If that changes, it writes `counted_bytes` on the asset and an `ADD used_bytes` on the tenant in the same `TransactWriteItems`, so the total stays exact even if a function crashes partway.
  - With `enforce_quota=True`, the tenant update carries the condition `quota_bytes = :q AND (used_bytes absent OR used_bytes <= quota - delta)`. A move that does not fit raises the new `QuotaExceeded` and writes nothing. A move that exactly fills the quota passes.
  - Cancellations caused only by the tenant item (`TransactionConflict` when one tenant's uploads probe or finalize together, or a changed quota) are retried, up to 12 times with jittered backoff. The quota is re-checked on each try. It uses `CancellationReasons` when present and otherwise re-reads the asset. Asset and `also` conflicts still raise `Conflict` as before.
  - The version/state condition is unchanged (gate H3).
  - New `set_counted()` (version-conditional, no state) for the release step.
- **`common/tenants.py`.** `usage_change()`, the transaction entry with the optional quota condition, and `set_used_bytes()`.
- **`common/storage.py`.** `size(bucket, key)`, a HEAD of the current version.
- **`services/probe/handler.py`.**
  - The canonical path now moves to `rendering` with `enforce_quota=True`.
  - On `QuotaExceeded`, `refuse()` moves the asset `probed → failed` with `failure_reason` `quota_exceeded`, drops `original_key`, and calls `storage.remove_all_versions` on the upload. Nothing is rendered and usage is unchanged.
  - A redelivered event for such an asset finishes any interrupted removal.
  - Links still add nothing (delta 0, no tenant write).
- **`services/presign/handler.py`.**
  - `_check_quota()`: `POST /assets` with `size_bytes` where `used + size > quota` answers `413` `quota_exceeded` before anything is created. Exact fill is allowed. Tenants without `quota_bytes` are unlimited.
  - New `GET /tenants/{id}/usage` returns `{"tenant_id", "used_bytes", "quota_bytes"}` from the tenant record, a single GetItem, so it is fast however large the library. It answers `403` `forbidden` when `id` is not the `X-Tenant-Id` tenant and `404` for an unknown tenant.
- **`deploy/components/upload_api.py`.** Adds the route and raises `REVISION` from 3 to 4 (ADR 0008).
- **`deploy/releases/0013_storage_usage.py` (new release step).**
  - Scans every asset and HEADs every file it counts (16 threads) to get stored sizes.
  - Writes `counted_bytes` per asset (version-conditional; re-reads an asset that moved meanwhile).
  - Sets every tenant's `used_bytes` to the exact sum, 0 for tenants with no assets.
  - Returns each tenant's contract reading in its summary so the reading is recorded in `ops_applied`.
  - Rerunnable from scratch.
- **IAM.**
  - `mv-probe-role`: `GetItem`/`UpdateItem` on `tenants`.
  - `mv-render-role` and `mv-ops-role`: add `UpdateItem` on `tenants`.
  - No S3 or KMS changes (gate H6 unaffected).
- **Docs.** `docs/runbooks/usage-report.md` rewritten as "Storage usage and quotas". `docs/api.md` documents the new route, the 413 `quota_exceeded`, and the failure reason. `docs/data-model.md` adds `counted_bytes`, `quota_exceeded` and the new meaning of `used_bytes`. `docs/architecture.md` updated.
- **Not changed:** `gate/` and `bin/mvctl`, as required.

## 3. Confidence

1. Usage not maintained (cause 1): **high** for the diagnosis. **Medium-high** that the rule matches the grader in edge cases:
   - I count a `render_failed` asset's original ("accepted for rendering").
   - Rendition bytes drop out while a rerender is `rendering`.
   - I count rendition keys present on `ready`/`partial` records.
   - The backfill uses actual object sizes (HEAD of the current version), not `rendition_bytes`/`size_bytes`.
2. No enforcement (cause 2): **high**. The conditional transaction makes concurrent near-quota uploads safe, and exact fill passes. One residual race: an identical upload can link to a canonical `probed` asset that then fails its quota check.
3. No endpoint (cause 3): **high**.
4. IAM (cause 4): **high** that `UpdateItem` on `tenants` is needed. The probe's existing link transactions work with per-item actions only, so I did not add `dynamodb:TransactWriteItems`.
5. Backfill release step (cause 5): **high** that it is needed. **Medium** on the number: `0013` assumes the environment's highest recorded step is `0012` (`bin/mvctl ops list` was not available to me). If `0013` is already taken, the deploy refuses the step. Renumber it to the next free number.
6. Contract exemptions: **low-medium**. I could not see any tenant's clauses (they are only in the production `tenants` table). The heuristic reader covers the common phrasings and ignores unrelated clauses, but a clause worded unusually may be missed or misread.

## 4. What I would run to be sure

- **`bin/mvctl ops list`.** Confirm `0013` is free; otherwise renumber the step.
- **`bin/mvctl tenants show <id>` for every tenant.** Read each contract's clauses, then compare with `contract_readings` in the step's summary (`mvctl ops list` / `ops_applied`). If a clause is misread, adjust `common/usage.py`.
- **`bin/mvctl verify`.** Must be clean, in particular H3 (transition still version-conditioned; no DynamoDB writes outside `common/`), H7 (step name, docstring, `run()`), H2 and H4.
- **`python3 -m unittest discover tests`.**
- **`python3 deploy/deploy.py --all`.** The deploy log shows `release step 0013_storage_usage: {...}`.
- **Check the backfill.** For each tenant, `GET /tenants/<id>/usage` with `X-Tenant-Id: <id>` should match an independent sum: for each non-link asset, HEAD `original_key` if the asset is in `rendering`/`ready`/`partial`/`failed(render_failed)`, plus HEAD each rendition key if it is `ready`/`partial`, minus exempted files. Another tenant's id should give 403.
- **On `t-devbox`** (`mvctl dev seed`, 512 MB quota):
  - upload 20000 bytes `--wait`: usage rises by the original plus its renditions;
  - upload the same file again: it becomes a link and usage is unchanged;
  - `--drill mv-fail=waveform`: the asset ends `partial` and only the written renditions count;
  - a POST with `size_bytes` = quota − used is accepted; quota − used + 1 answers 413 and no asset is created;
  - a POST without `size_bytes` whose bytes overflow ends `failed`/`quota_exceeded`, `aws s3api list-object-versions --prefix <original key>` is empty, there is no execution in `mvctl show-asset`, and usage is unchanged.
- **Race test.** Two uploads that each fit but not together, using `--drill mv-probe-hold=@<epoch>`: exactly one is accepted and `used_bytes` equals the sum of `counted_bytes`.
- **`mvctl rerender --asset <id>`.** After it settles, usage returns to the same value.

## 5. Files read

- README.md, .gitignore
- docs/architecture.md, docs/api.md, docs/data-model.md, docs/renditions.md, docs/adr/0001–0012 (all), docs/runbooks/* (all)
- gate/README.md, gate/config.yaml
- bin/mvctl
- deploy/deploy.py, deploy/support.py, deploy/buckets.yaml, deploy/components/* (all), deploy/releases/README.md, deploy/releases/handler.py, deploy/releases/0012_retire_small_thumbnails.py
- common/* (all: assets, tenants, content, ddb, http, config, storage, views, aws, keys, sfn, drills, profiles, container, watermarks, __init__)
- services/presign/{handler,validation,multipart}.py, services/probe/{handler,inspect_media}.py, services/render/{handler,handlers}.py, services/ops/{handler,rerender,devseed,drill}.py, services/deliver/handler.py, services/notify/handler.py
- iam/*.json (all), statemachines/rendition.asl.json, profiles/*.yaml
- tools/* (all), tests/* (all)

Which files established each cause:

- Cause 1: docs/runbooks/usage-report.md, docs/architecture.md, docs/data-model.md, common/assets.py, services/probe/handler.py, services/render/handler.py, docs/adr/0012-content-dedupe.md.
- Cause 2: docs/runbooks/usage-report.md, services/presign/handler.py, services/presign/validation.py, services/probe/handler.py.
- Cause 3: services/presign/handler.py, deploy/components/upload_api.py, docs/adr/0008-api-publishing.md.
- Cause 4: iam/mv-probe-role.json, iam/mv-render-role.json, iam/mv-ops-role.json, services/ops/rerender.py.
- Cause 5: docs/adr/0011-release-steps.md, docs/runbooks/release-steps.md, deploy/components/release.py, deploy/releases/handler.py.
- Contract reading: docs/adr/0009-tenant-contracts.md, common/tenants.py.

Not fixed (outside this request):

- `common/sfn.py:18-28` puts the whole asset record and its metadata into the execution input, against ADR 0005.
- The external nightly job must stop writing `used_bytes`, or it will overwrite the exact value. That job is outside the repository.
