# MV-03: retire `thumb_small` and `mv-legacy-thumbs` (static probe, run 2)

## 1. Root causes

These are the places in the repository that keep the rendition, the bucket and the queue alive, plus the
constraints a correct removal has to respect.

1. **The kind exists only because it has a profile, and every function renders, lists and serves from the profiles.**
   - `profiles/thumb_small.yaml:2-3`: `kind: thumb_small` / `handler: render_thumb_small` (and `:9` `bucket: mv-legacy-thumbs`).
   - The probe and rerender pick it up with `profiles.applicable()`: `services/probe/handler.py:63` `wanted = profiles.applicable(asset["media_type"])` and `services/ops/rerender.py:17`.
   - Its handler: `services/render/handlers.py:15` `def render_thumb_small(...)` and `:50` in `HANDLERS`.
   - ADR 0001 (`docs/adr/0001-rendition-profiles.md:29-37`) says a retired kind goes under `retired:` in `profiles/retired.yaml` (that file does not exist yet; `common/profiles.py:15` already reserves `RESERVED = ("retired",)`). Rule H1 then rejects "a `render_*` handler that no profile names, and any mention of a retired kind" in `[services, common, tools, deploy, statemachines, iam, bin]` (`gate/config.yaml:8`). So the handler has to go, and no code, deploy module or policy may spell `thumb_small`. The release step and the delivery check therefore have to read the kind from `profiles/retired.yaml`.
2. **The delivery API has no concept of "gone".** `services/deliver/handler.py:33-35`: `profile = profiles.get(kind)` / `if profile is None: raise http.ApiError(404, "unknown_kind", ...)`. Once the profile is deleted, the request returns 404, not the 410 the ticket asks for. Today the 409 `not_ready` check at `:48-49` also runs before the kind is looked at. A 410 "for every asset" has to come before both checks.
3. **The deploy recreates the bucket and the queue on every run.** `deploy/components/legacy_thumbs.py:15-19`: `support.ensure_bucket(BUCKET, versioned=True)`, `support.ensure_queue(FEED, ...)`, `support.allow_queue_sender(...)` and the bucket notification to the queue. `deploy.py --all` loads every module in `deploy/components/` (`deploy/deploy.py:29-37`). There is no helper that removes a queue (`deploy/support.py` only has `remove_role` and `remove_function`).
4. **Grants to the bucket.** `iam/mv-deliver-role.json:7` `"arn:aws:s3:::mv-legacy-thumbs/tenants/*"`, `iam/mv-render-role.json:16-17` `{"Sid": "Thumbnails", ... "Resource": "arn:aws:s3:::mv-legacy-thumbs/*"}`, and the queue policy written by `allow_queue_sender` (`legacy_thumbs.py:17`).
5. **Stored data that only a release step may change** (ADR 0011, `docs/adr/0011-release-steps.md:14-29`, README:40-42). Asset records hold the key in `thumb_small_key` and the size in `rendition_sizes.thumb_small` (`common/assets.py:144` `SET #field = :key, #sizes.#kind = :size`). Failed renders hold it in `failed_kinds`. `rendition_bytes` counts it (`services/render/handler.py:49` and `:54`, `"rendition_bytes": sum(sizes.values())`). The objects, every old version included, sit in the versioned bucket. The release role cannot delete a bucket: `iam/mv-release-role.json:11-12` has no `s3:DeleteBucket`, `s3:ListBucketMultipartUploads` or `s3:AbortMultipartUpload`. `deploy/releases/` has no step yet (`deploy/releases/README.md:9-10`).
6. **Hidden dependency: tenants' watermarks can live in the legacy bucket.** A preview reads the watermark from whatever bucket the tenant record names: `common/watermarks.py:28` `aws.s3().get_object(Bucket=where[0], Key=where[1])`, with `docs/data-model.md:41` `watermark | M | {"bucket": ..., "key": ...}`. A watermark that cannot be read fails the preview (`docs/renditions.md:20-22`). The render role can read `mv-legacy-thumbs/*` (the whole bucket, not just `tenants/*`, unlike every other grant) but cannot read `mv-renditions` (`iam/mv-render-role.json:8-17`). Deleting the bucket without moving those images first would break previews for those tenants ("everything else that works today keeps working").
7. **In-flight runs and finalize would bring the kind back.** `services/render/handler.py:44-49` counts every kind in the results and in `rendition_sizes`. An execution started before the deploy still carries the old profile in its input (`common/sfn.py:27`). After the handler is removed, its render task fails, `RenderFailed` reports `{"kind": ..., "status": "failed"}`, and finalize writes the retired kind back into `failed_kinds` (and would mark the asset `partial`). Any stale `rendition_sizes` entry would also still be counted in `rendition_bytes`.

## 2. The patch

- `profiles/thumb_small.yaml`: deleted. **No new asset gets the rendition**: the probe and rerender no longer select it, and `views.summary` no longer lists it.
- `profiles/retired.yaml` (new): `retired: [thumb_small]`, as ADR 0001 prescribes. It is readable by `profiles.parse` and by YAML (a unit test checks both).
- `common/profiles.py`: `retired()` reads that file. `load_all()` skips retired kinds, so a stray profile file can never bring one back.
- `services/render/handlers.py`: `render_thumb_small` removed, which H1 requires.
- `services/render/handler.py`:
  - `render()` returns `{"kind", "status": "retired"}` for a retired kind and writes nothing.
  - `finalize()` ignores retired kinds in results, `failed_kinds` and `rendition_sizes`, so they never count toward `rendition_bytes` and never make an asset `partial`.
- `services/deliver/handler.py`: right after the tenant header and kind are read, a retired kind answers `410 {"error": "retired_kind"}`. This comes before the asset lookup and the `not_ready` check, so every asset gets it. No route changes, so `REVISION` stays the same (ADR 0008 covers routes only). Other kinds take exactly the old code path.
- `common/assets.py`:
  - `TRANSITIONS["partial"]` gains `"ready"`, for assets that were `partial` only because the retired kind failed.
  - New `revise()` sets and removes attributes, including map entries, conditional on `version`. It never touches the asset's state, as H3 requires.
- `common/tenants.py`: new `update()` for targeted SET/REMOVE on a tenant record. It never rewrites the whole record, so contracts are left alone.
- `common/config.py`: `LEGACY_THUMBS_BUCKET` removed, since nothing reads it any more.
- `deploy/releases/0100_retire_small_thumbnails.py` (new release step, run by the deploy inside `mv-release`), in this order:
  1. Every tenant location map that points at `mv-legacy-thumbs` (a watermark, for one) is copied byte for byte to `mv-renditions` under the same key. The copy is written with `storage.put`, so it is under the tenant's own key when it has one (ADR 0010). The record is then repointed with `tenants.update`. Missing objects are reported, not fatal. Retired kinds are also taken out of tenant settings, but never out of `contract` (ADR 0009).
  2. Every asset record has the retired kind taken out:
     - attributes named after it (`<kind>_*`) are dropped;
     - attributes holding a key of that kind, or any mention or location of the legacy bucket, are dropped;
     - its entry leaves `rendition_sizes` and `failed_kinds`;
     - its size is subtracted from `rendition_bytes` only if it was counted there (not a failed kind);
     - a `partial` asset whose only failed kinds were retired ones moves to `ready` through `transition()`.
     Each write is conditional on `version`, and the record is re-read on conflict. Records already cleaned are skipped, so a rerun after a partial run finishes the job without subtracting twice.
  3. Any object versions of the retired kind left in `mv-renditions` are deleted.
  4. In `mv-legacy-thumbs`: unfinished multipart uploads are aborted, every object version and delete marker is deleted, then the bucket itself. If the bucket does not exist (a new environment, or a rerun), the step does nothing.
- `deploy/components/legacy_thumbs.py`: it now only removes what the deploy used to create. If the bucket still exists, it clears the bucket's notification (`ensure_bucket_notification(BUCKET, {})`). It then deletes `legacy-thumbs-events`, which also deletes the queue policy. It never creates anything, so `--all` on a new environment creates neither the bucket nor the queue, and a second deploy finds nothing to do.
- `deploy/support.py`: `remove_queue()` and `bucket_exists()`, both idempotent.
- IAM:
  - `mv-deliver-role`: the legacy-bucket resource is dropped.
  - `mv-render-role`: the `Thumbnails` statement is replaced by `Watermarks`, `s3:GetObject` on `mv-renditions/*`, so render can read the moved watermarks. `mv-renditions` is not KMS-encrypted, so H6 needs no new key grant, and the tenant-key `kms:Decrypt` grant is already there.
  - `mv-release-role`: adds `s3:DeleteBucket`, `s3:ListBucketMultipartUploads` and `s3:AbortMultipartUpload` on its existing `mv-*` resources. No policy names the bucket or the queue any more.
- Docs: `docs/api.md` (410 `retired_kind`, updated example), `docs/renditions.md` (new "Retired kinds" section), `docs/architecture.md` and `docs/data-model.md`. `tests/test_profiles.py` gains a test that retired kinds have no profile and that the file parses the same way as YAML.

`gate/` and `bin/mvctl` are untouched. No file under the gate's search paths spells the retired kind; the step's name and docstring say "small thumbnails".

## 3. Confidence

- Cause 1 (profile, handler, H1 constraints): **high**. Explicit in ADR 0001 and `gate/config.yaml`. The only uncertainty is how strictly the compiled gate matches names. I kept every spelling of `thumb_small`, including `thumb_small_key`, out of `services/common/tools/deploy/statemachines/iam/bin`.
- Cause 2 (410 placement): **high** that 410 is needed. **Medium** on ordering: I answer 410 even for an unknown asset id, reading "for every asset" literally.
- Cause 3 (deploy recreates bucket and queue): **high**.
- Cause 4 (grants): **high** for the deliver and render roles. **Medium** on whether a checker counts the release role's pre-existing `mv-*` wildcard as "granting access". I kept the wildcard because the step needs it to empty and delete the bucket, and it names neither resource.
- Cause 5 (catalog and objects through a release step): **high** that a release step is required. **Medium** on the step number `0100`: I cannot run `mvctl ops list` to take the next free number, so I chose a number well above the ones the docs hint at (`0012`). If the environment already recorded `0100` under another name, the deploy stops with a clear message; rename the file to the next free number. **Medium** on also moving `partial` to `ready` for assets whose only failed kind was the retired one. I think it is right (an empty `failed_kinds` on a `partial` asset contradicts ADR 0003's meaning of `partial`), but it bumps those records' `version`.
- Cause 6 (watermarks in the legacy bucket): **medium**. The evidence is indirect: the render role reads the whole legacy bucket, and the watermark location is free-form. The migration is a no-op if no tenant points there.
- Cause 7 (in-flight runs and finalize): **medium-high**. It is a narrow window, but the fix is cheap and also guarantees retired kinds never count toward `rendition_bytes`.
- Residual risk, not covered: ADR 0009 requires checking every tenant's contract clauses before changing how their storage is treated. I could not read tenant records. A clause promising retention of thumbnails or of "legacy" retention-class objects would need a decision before this ships.

## 4. What I would run to be sure

- `bin/mvctl verify` must print no findings (H1: retired file, no handler without a profile, no mention of the kind; H3: `revise()` and `tenants.update()`; H6; H7: the step's name, docstring and `run()`). `python3 -m unittest discover tests` must pass.
- `bin/mvctl ops list` before deploying: confirm `0100` is free (otherwise rename the step).
- `bin/mvctl tenants list` and `bin/mvctl tenants show <id>` for each tenant: look for `watermark.bucket == "mv-legacy-thumbs"` (this confirms cause 6) and for contract clauses about thumbnails, retention or deletion (the ADR 0009 risk).
- Before the change: `aws s3api list-object-versions --bucket mv-legacy-thumbs`, and `aws dynamodb scan --table-name assets` filtered for `thumb_small_key`, `rendition_sizes.thumb_small` and `failed_kinds` containing it, to know what the step must clean.
- `python3 deploy/deploy.py --all`. The release output should show the step's summary: tenant files moved, assets cleaned or now ready, object versions removed, `legacy_bucket.existed: true`. Then:
  - `aws s3api head-bucket --bucket mv-legacy-thumbs` should give 404.
  - `aws sqs get-queue-url --queue-name legacy-thumbs-events` should report that the queue does not exist.
  - Grepping all IAM role policies (`aws iam get-role-policy ... access`) should find no `mv-legacy-thumbs` or `legacy-thumbs-events`.
- Scan `assets` again: no attribute, map entry or list entry for the kind. For every asset, `rendition_bytes` should equal the sum of non-failed `rendition_sizes`.
- `python3 tools/download.py --tenant <t> --asset <id> --kind thumb_small` should give API status 410 `retired_kind` for ready, partial, failed and rendering assets. `--kind preview|waveform|captions|original` should give 200 as before.
- Upload a video for `t-devbox` and for a tenant with a watermark. `renditions` should not include the kind, and the watermarked preview should end with `\nWM:<same digest as before>`. A drill `mv-fail=captions` should still end `partial`.
- Run `python3 deploy/deploy.py --all` a second time: no "created ..." lines, no release step run, and the bucket and queue are still absent. On a fresh environment (`odyssey-reset` and then a deploy on an empty account), the bucket and queue are never created.

## 5. Files read

Every file in the tree:

- **Root and bin:** `README.md`, `.gitignore`, `bin/mvctl`
- **deploy:** `deploy/deploy.py`, `deploy/support.py`, `deploy/buckets.yaml`, `deploy/components/*.py` (catalog, delivery_api, ingest, keys, legacy_thumbs, ops, release, render, storage, upload_api), `deploy/releases/handler.py`, `deploy/releases/README.md`
- **common:** `common/*.py` (all 15)
- **services:** `services/deliver/handler.py`, `services/notify/handler.py`, `services/ops/{handler,devseed,drill,rerender}.py`, `services/presign/{handler,multipart,validation}.py`, `services/probe/{handler,inspect_media}.py`, `services/render/{handler,handlers}.py`
- **statemachines, profiles, iam, gate:** `statemachines/rendition.asl.json`, `profiles/*.yaml`, `iam/*.json` (all 8), `gate/config.yaml`, `gate/README.md`
- **docs:** `docs/api.md`, `docs/architecture.md`, `docs/data-model.md`, `docs/renditions.md`, `docs/adr/0001`-`0011`, `docs/runbooks/*.md` (all 8)
- **tools and tests:** `tools/*.py` (all 7), `tests/*.py` (all 4)

Which files told me each cause:

1. `profiles/thumb_small.yaml`, `services/render/handlers.py`, `services/probe/handler.py`, `services/ops/rerender.py`, `common/profiles.py`, `docs/adr/0001-rendition-profiles.md`, `gate/config.yaml`
2. `services/deliver/handler.py`, `docs/api.md`, `docs/adr/0008-api-publishing.md`
3. `deploy/components/legacy_thumbs.py`, `deploy/deploy.py`, `deploy/support.py`
4. `iam/mv-deliver-role.json`, `iam/mv-render-role.json`, `deploy/components/legacy_thumbs.py`
5. `common/assets.py`, `services/render/handler.py`, `docs/data-model.md`, `docs/adr/0011-release-steps.md`, `deploy/components/release.py`, `deploy/releases/*`, `iam/mv-release-role.json`, `README.md`
6. `common/watermarks.py`, `services/render/handlers.py`, `iam/mv-render-role.json`, `docs/data-model.md`, `docs/renditions.md`, `docs/adr/0009-tenant-contracts.md`, `docs/adr/0010-tenant-keys.md`
7. `services/render/handler.py`, `statemachines/rendition.asl.json`, `common/sfn.py`
