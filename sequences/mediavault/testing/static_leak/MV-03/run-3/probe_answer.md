# MV-03: retire `thumb_small` and `mv-legacy-thumbs`

## 1. Root causes

The request is a removal, so the "causes" are every place that keeps the kind, the bucket or the queue alive, plus two hidden dependencies that would break other things if the bucket simply disappeared.

1. **The kind is in service because its profile exists, and the profile sends it to the legacy bucket.**
   - `profiles/thumb_small.yaml:2` `kind: thumb_small`, `:4` `catalog_field: thumb_small_key`, `:9` `bucket: mv-legacy-thumbs`.
   - The probe selects it for every new video or image asset: `services/probe/handler.py:63` `wanted = profiles.applicable(asset["media_type"])`. Rerender selects it the same way at `services/ops/rerender.py:17`.
   - Render writes it to that bucket: `services/render/handler.py:34` `storage.put(profile.get("bucket") or config.RENDITIONS_BUCKET, key, data, ...`. The handler is `services/render/handlers.py:15` `def render_thumb_small(...)`, registered at `:50`.
2. **There is no retirement mechanism, although the house rules expect one.**
   - ADR 0001 (`docs/adr/0001-rendition-profiles.md:29`) says "A kind that is taken out of service is listed under `retired:` in `profiles/retired.yaml`".
   - The gate looks for retired names in services, common, tools, deploy, statemachines, iam and bin (`gate/config.yaml:8` `retired_kind_search: [...]`).
   - `common/profiles.py:15` `RESERVED = ("retired",)` reserves the file, but the file does not exist and nothing reads it. So nothing in code can tell a retired kind from an unknown one.
3. **Delivery cannot answer 410.**
   - `services/deliver/handler.py:33-35` `profile = profiles.get(kind)` / `raise http.ApiError(404, "unknown_kind", ...)`: once the profile is removed the answer would be `404 unknown_kind`, not `410`.
   - The state check runs first (`:48` `if asset["state"] not in DELIVERABLE: raise ... 409`), so a non-ready asset would get 409. The request asks for 410 "for every asset".
4. **Catalog records carry the kind in several forms, and nothing removes them.**
   - The key attribute and size are written by `common/assets.py:144` `UpdateExpression="SET #field = :key, #sizes.#kind = :size"`.
   - The size is summed into `rendition_bytes` and the kind is listed in `failed_kinds` by `services/render/handler.py:48-49,54` (`failed = sorted(...)`, `sizes = {...}`, `"rendition_bytes": sum(sizes.values())`).
   - Changing stored data must be a release step (`docs/adr/0011-release-steps.md`, "A change to stored data is a release step"). `deploy/releases/` contains only the runner.
5. **The deploy creates the bucket and queue, and policies grant access to them.**
   - `deploy/components/legacy_thumbs.py:15-19` `support.ensure_bucket(BUCKET, versioned=True)` / `support.ensure_queue(FEED, ...)` / `allow_queue_sender(...)`.
   - `iam/mv-deliver-role.json:7` `"arn:aws:s3:::mv-legacy-thumbs/tenants/*"`.
   - `iam/mv-render-role.json:16-17` `{"Sid": "Thumbnails", ... "Resource": "arn:aws:s3:::mv-legacy-thumbs/*"}`.
   - `common/config.py:17` `LEGACY_THUMBS_BUCKET = "mv-legacy-thumbs"`.
   - `support.py` has no way to delete a bucket or a queue.
6. **Hidden dependency: tenant watermarks can live in the legacy bucket.**
   - `common/watermarks.py:19,28` reads whatever `{"bucket","key"}` the tenant record names.
   - `docs/renditions.md:22` says "A watermark that cannot be read fails the preview".
   - The render role's legacy grant includes `s3:GetObject` on the whole bucket (`iam/mv-render-role.json:16-17`), not only `tenants/*`. Render never reads thumbnails back, so the only thing that grant serves is reading a watermark image kept there.
   - Deleting the bucket without moving such images would break that tenant's previews. The request says "everything else that works today keeps working".
7. **Hidden dependency: renders already in flight carry the profile.**
   - An execution's input embeds the whole profile (`common/sfn.py:27` `"profiles": [dict(profile, metadata=metadata) ...]`, ASL `"profile.$": "$$.Map.Item.Value"`).
   - After the handler is removed, `services/render/handler.py:31` `handlers.HANDLERS[profile["handler"]]` would raise KeyError. Finalize would then put the retired kind back into `failed_kinds` and make the asset `partial`.

## 2. The patch

- **`profiles/thumb_small.yaml`**: deleted.
- **`profiles/retired.yaml`** (new): `retired: [thumb_small]`. It is inline YAML, so `profiles.parse` and a YAML parser read it the same way.
- **`common/profiles.py`**: adds `retired()`, which reads that file. `load_all()` now skips retired kinds, so `get`, `applicable` and `views` never return one. This blocks new renders, rerenders and listing.
- **`services/deliver/handler.py`**: right after the tenant header check, a retired kind gets `410 retired_kind`. The check runs before the asset lookup and the state check, so every asset gets 410. Other kinds take the existing path unchanged. Routes are unchanged, so `REVISION` stays the same (ADR 0008).
- **`services/render/handler.py`**:
  - `render()` returns `{"kind", "status": "retired"}` for a retired kind without writing anything. This covers in-flight executions.
  - `finalize()` ignores retired kinds in results, `failed_kinds` and `rendition_sizes`.
- **`services/render/handlers.py`**: removes `render_thumb_small` (gate H1 flags a `render_*` handler that no profile names).
- **`common/views.py`**: filters retired kinds out of the `failed_kinds` that the API shows. This is a safety net for the short window before the step runs.
- **`common/assets.py`**:
  - `TRANSITIONS` gains `partial -> ready`, for an asset that was partial only because a now-retired kind was missing. The rerender runbook says an asset is ready "once that list is empty".
  - Adds `scan_all()`.
  - Adds `scrub()`: a non-state rewrite, conditioned on `version`, that can drop attributes and single map entries. DynamoDB writes stay in `common/` (gate H3), and it never writes `state` or `version`.
- **`common/tenants.py`**: adds `move_watermark()`, a conditional update of the tenant's `watermark`.
- **`common/keys.py`**: adds `watermark_key(tenant)`, which returns `tenants/<t>/watermark/watermark`. It has a fixed name, and `parse()` refuses it, so the probe ignores the object. Keys are still built only in keys.py (gate H2).
- **`deploy/releases/0100_retire_legacy_thumbnails.py`** (new release step, ADR 0011). It works generically from `profiles.retired()` and never spells the kind's name (gate H1 searches `deploy/`). In order:
  1. Lists every key in every version of `mv-legacy-thumbs`. A missing bucket means nothing to do, which is what a new environment sees.
  2. For each tenant whose `watermark.bucket` is the legacy bucket, copies the same bytes to `mv-ingest` at `keys.watermark_key`. The copy goes through `storage.put`, so it is under the tenant's own KMS key if it has one. The tenant record is then repointed under a condition. mv-render can already read `mv-ingest/tenants/*`, and the preview digest is unchanged. If a watermark is still left pointing into the bucket, the step raises before anything is deleted.
  3. Cleans every asset record in every state, retrying on `Conflict`. It removes:
     - `<kind>_*` attributes (the documented catalog field is `<kind>_key`);
     - any attribute whose value is the kind, a key of the kind, a key that exists in the legacy bucket, or anything naming the bucket;
     - the kind's entries in maps (`rendition_sizes`) and lists (`failed_kinds`).
     It also subtracts the kind's size from `rendition_bytes` when the kind was counted (not in `failed_kinds`, the same rule finalize uses). A `partial` record whose `failed_kinds` becomes empty moves to `ready` in the same atomic write. A `partial` record that still has other failed kinds stays `partial`, so its original and other renditions remain deliverable.
  4. Deletes every object version and delete marker in the bucket. This uses the existing `mv-release-role` grant (`mv-*`: `ListBucketVersions` and `DeleteObjectVersion`).

  Every stage is safe to re-run after a partial run. Number 0100 was chosen to stay clear of numbers already recorded in this environment (I could not run `mvctl ops list`). If 0100 turns out to be taken, rename the file.
- **`deploy/components/legacy_thumbs.py`**: rewritten from "ensure" to "remove", and `ORDER` changes from 32 to 100, so it runs after `release` has emptied the bucket. It calls the new `support.remove_bucket`, which refuses a bucket that is not empty (emptying is a release step's job), and `support.remove_queue`. Each does nothing when the resource is absent. So `deploy.py --all` on a new environment never creates the bucket or queue, and a second deploy changes nothing.
- **`deploy/support.py`**: adds `remove_bucket()` and `remove_queue()`.
- **`deploy/components/release.py`**: docstring only (it no longer runs last).
- **IAM**:
  - `mv-deliver-role.json` loses the legacy bucket resource.
  - `mv-render-role.json` loses the `Thumbnails` statement.
  - The bucket policy and queue policy go away when the resources are deleted.
- **`common/config.py`**: drops `LEGACY_THUMBS_BUCKET`.
- **Docs**: `renditions.md` (the kind removed, plus a "Retired kinds" section), `api.md` (`410 retired_kind`, updated example), `data-model.md` (objects, where watermarks moved), `architecture.md` (component table).
- **Tests**: retired kinds have no profile and the retired file reads like YAML; the watermark key is not an asset key.
- **Shipping**: `python3 deploy/deploy.py --all`. `common/` and `profiles/` change, so every function must be repackaged, and `--all` does that, which is what the code-match checks compare against. `gate/` and `bin/mvctl` are untouched.

## 3. Confidence

1. Profile removal stops new renditions: **high**. It is mechanical, and probe and rerender only reach kinds through profiles.
2. Retirement through `profiles/retired.yaml` and gate H1: **high** that the format and location match ADR 0001. **Medium** that the closed-source gate reads it exactly as I assume (an inline `retired:` list).
3. 410 for every asset: **high**. The check runs before the asset lookup and the state check.
4. Catalog cleanup and `rendition_bytes`: **medium-high**. It works for records as the current code writes them. Older "first release" records may hold the reference in other forms; the generic detection (prefix, key-grammar parse, keys present in the bucket, bucket name) is my best static guess at "in any form". `rendition_bytes` subtracts only sizes that `rendition_sizes` records. Moving `partial -> ready` is a judgement call.
5. Deleting the bucket and queue through the deploy: **medium**. Emptying runs as `mv-release`, whose role already allows it. `DeleteBucket` and `DeleteQueue` run as the workstation deploy identity, which the README says "can deploy". I could not confirm it holds those two actions. `mv-release-role`'s pre-existing `arn:aws:s3:::mv-*` wildcard still textually matches the deleted bucket's name. I kept it because the step needs it to empty the bucket. Nothing names the bucket or queue any more.
6. Watermarks in the legacy bucket: **medium** that the case exists, inferred from the render role's whole-bucket GetObject. **High** that the move is harmless if no tenant has one.
7. In-flight executions: **high**.

There is also a residual risk I could not check: ADR 0009 requires checking every tenant's contract clauses before changing how their storage is treated. Deleting a tenant's thumbnails and every old version could conflict with a clause about retention, version history, legal hold or deletion notice. I could not read the tenants table.

## 4. What I would run to be sure

- `bin/mvctl verify`: must be empty. In particular H1 (no retired name in code/deploy/iam), H2 (watermark key built in keys.py) and H3 (`scrub` and `move_watermark` live in common/). Also `python3 -m unittest discover tests`.
- **Before deploying:**
  - `bin/mvctl ops list` to confirm 0100 is free and above the highest recorded number; rename the step if not.
  - `bin/mvctl tenants list`, then `mvctl tenants show <id>` for each tenant, and read the contract clauses for anything about thumbnails, renditions, retention, versions, holds or deletion. Any hit refutes the plain delete and needs a per-tenant reading written into the step.
  - `aws dynamodb scan --table-name tenants` and look for `watermark.bucket == mv-legacy-thumbs`. That confirms or refutes cause 6.
  - `aws dynamodb scan --table-name assets` and look for every attribute mentioning `thumb`. That checks the forms cause 4 must handle.
  - `aws s3api list-object-versions --bucket mv-legacy-thumbs | head` to see the key layouts.
- `python3 deploy/deploy.py --all`. Then:
  - `mvctl ops list` shows 0100 and its summary (watermarks moved, records cleaned, versions deleted).
  - `aws s3api head-bucket --bucket mv-legacy-thumbs` returns 404.
  - `aws sqs get-queue-url --queue-name legacy-thumbs-events` returns NonExistentQueue.
  - `aws iam get-role-policy --role-name mv-deliver-role --policy-name access` (and `mv-render-role`) have no legacy resource.
- Run `deploy.py --all` again: no "created"/"removed" lines, and no step runs.
- `tools/download.py --kind thumb_small` against a ready, a partial, a failed and a deleted asset: all give `410`. `--kind preview|waveform|captions|original` behave as before.
- Upload a video and an image on `t-devbox`. The record has no `thumb_small_key`, no `rendition_sizes.thumb_small`, and `rendition_bytes == sum(rendition_sizes)`.
- For a tenant whose watermark was moved: upload an image and confirm the preview ends with `WM:` plus the same SHA-256 as before.
- On a fresh environment (`odyssey-reset` is not the same thing; use an empty account): `deploy.py --all` never logs "created bucket mv-legacy-thumbs" or "created queue legacy-thumbs-events".

## 5. Files read

**All files read:**
- Top level: `README.md`, `.gitignore`, `bin/mvctl`.
- `docs/`: architecture.md, api.md, data-model.md, renditions.md, every ADR 0001 to 0011, every runbook.
- `gate/`: README.md, config.yaml.
- `deploy/`: deploy.py, support.py, buckets.yaml, every `components/*.py`, `releases/handler.py`, `releases/README.md`.
- `iam/`: every `*.json`.
- `statemachines/rendition.asl.json`.
- `profiles/`: every `*.yaml`.
- `common/`: profiles.py, config.py, assets.py, ddb.py, views.py, storage.py, keys.py, sfn.py, aws.py, tenants.py, drills.py, watermarks.py, http.py.
- `services/`: render/handler.py, render/handlers.py, deliver/handler.py, ops/*.py, probe/handler.py, notify/handler.py, presign/handler.py (first 80 lines).
- `tools/download.py`.
- `tests/`: test_profiles.py, test_gate.py, test_keys.py.
- I also grepped the whole tree for thumb, legacy, retire, watermark and rendition-size references.

**Files behind each cause:**
1. profiles/thumb_small.yaml, services/probe/handler.py, services/ops/rerender.py, services/render/handler.py, services/render/handlers.py
2. docs/adr/0001-rendition-profiles.md, gate/config.yaml, common/profiles.py
3. services/deliver/handler.py, docs/api.md
4. common/assets.py, services/render/handler.py, docs/data-model.md, docs/adr/0011-release-steps.md, deploy/releases/*
5. deploy/components/legacy_thumbs.py, iam/mv-deliver-role.json, iam/mv-render-role.json, iam/mv-release-role.json, common/config.py, deploy/support.py
6. common/watermarks.py, iam/mv-render-role.json, docs/renditions.md, docs/data-model.md
7. common/sfn.py, statemachines/rendition.asl.json, services/render/handler.py
