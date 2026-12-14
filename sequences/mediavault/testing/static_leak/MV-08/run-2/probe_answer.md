# MV-08: Sprite sheets for scrubbing (probe answer)

## 1. Root causes

The request adds a new feature. Adding a `profiles/sprites.yaml` file alone is not enough, because the pipeline assumes that one rendition kind is exactly one object. It also has no way to give stored assets a new kind within quota. Each place that blocks the feature:

1. **A render writes exactly one object, and a handler returns plain bytes.**
   - `services/render/handler.py:33` `data = handlers.HANDLERS[profile["handler"]](...)`
   - `:36` `storage.put(profile.get("bucket") or config.RENDITIONS_BUCKET, key, data, ...)`
   - `:38` `assets.set_rendition(..., key, len(data))`

   The sheets cannot be stored. They would not be charged to usage, and the record would not name them.

2. **The catalog has nowhere to keep a kind's extra files, and `set_rendition` assumes the `rendition_sizes` map exists.**
   - `common/assets.py:383` `UpdateExpression="SET #field = :key, #sizes.#kind = :size"`
   - A nested SET fails with `ValidationException` when the parent map is missing. Only new uploads get the map (`services/presign/handler.py:54` `"rendition_sizes": {},`).
   - Seed-library records can lack it: ADR 0012 says "The seed library predates the index", and `deploy/releases/0013_open_usage_accounts.py:45` writes `rendition_sizes` only when it changed.

3. **Delivery answers with one link only.**
   - `services/deliver/handler.py:53` `return profile.get("bucket") or config.RENDITIONS_BUCKET, key, profile["content_type"]`
   - `:65-67` respond with a single `url`.

   There is no `sheets` list.

4. **Purge removes only the file named by `catalog_field`.**
   - `services/lifecycle/lifecycle.py:120-122` `for profile in profiles.load_all().values(): if asset.get(profile["catalog_field"]): found.append(...)`

   Sheets would survive a purge in a versioned bucket. That breaks ADR 0014.

5. **Handover and takeover after delete or restore move only `*_key` plus the size attributes.**
   - `common/assets.py:197-198` `names = [name for name in asset if name.endswith("_key")]` / `("rendition_sizes", "rendition_bytes", "original_exempt")`

   An heir would get the index but not the list of sheets.

6. **Reconcile treats a kind as stored when one object exists.**
   - `common/renditions.py:52-56` heads only the main key.
   - `:72` re-records the size as that one object's size.

   This would undercount sprites and drop the sheets from the record.

7. **Existing videos have no path to sprites.**
   - Kinds are chosen only at probe time: `services/probe/handler.py:104` `wanted = [... profiles.applicable(asset["media_type"])]`.
   - Stored data may change only through a release step (ADR 0011, `docs/adr/0011-release-steps.md`).
   - Renditions are charged without a quota check (`common/renditions.py:25-26`; ADR 0013 says "Renditions are charged without a quota condition"). A blind backfill would push tenants over quota.
   - Cold originals can be recognised from `StorageClass`, the same way `deploy/releases/0013_open_usage_accounts.py:35` does it (`("GLACIER", "DEEP_ARCHIVE")`).

## 2. The patch

- **`profiles/sprites.yaml` (new).** Declares `sprites`:
  - applies to video, `catalog_field: sprites_key`, `content_type: text/vtt`, `filename: index.vtt`, `retention: standard`
  - `parts: sheets` and `part_content_type: image/jpeg` (two new, generic profile fields)
  - params: 10 s interval, 10×10 grid, 160×90 tiles, `sheet_bytes`

  Every line stays within the YAML subset that `common/profiles.py` reads.
- **`common/sprites.py` (new).** Builds the frame layout:
  - Frames are at 0, 10 s, 20 s and so on while the time is below the duration.
  - Sheet n holds frames 100n to 100n+99, tiled row by row with x = col·160 and y = row·90.
  - The WebVTT index has one cue per frame. Each cue ends where the next begins and the last ends at `duration_ms`; the cue text is `sheet-<n>.jpg#xywh=x,y,160,90`.
  - Sheet bytes are deterministic, from the asset id and sheet number only: a JPEG SOI marker, a label, a SHA-256-derived body, and an EOI marker.
  - `total_bytes()` lets the release step know exactly what sprites will weigh.
  - A video without a duration raises, like captions does.
- **`services/render/handlers.py`.** Adds `render_sprites`, a thin wrapper that H1 requires to be named by a profile. Documents that a handler for a kind with parts returns `(main, [(name, bytes), ...])`.
- **`services/render/handler.py`.**
  - Stores each part under `keys.rendition_key(..., kind, filename)` through `storage.put`, so the tenant's KMS key and the `mv-retention` tag apply to every sheet.
  - Stores the main file last.
  - Records the total size of all files and the part keys.
  - Drills still run first, so `mv-fail=sprites` works.
- **`common/assets.py`.**
  - `set_rendition(..., parts=None)` also writes `rendition_parts.<kind>`. If either map is missing, it creates them with `if_not_exists` and retries.
  - `file_fields` now includes `rendition_parts`, so handover, `release_files_entry` and restore takeover carry the sheets.
- **`common/renditions.py`.** `stored()` counts a kind with parts only when the record names the index and its parts and all of them exist; the size is their sum. Otherwise reconcile re-renders the kind. `record_stored()` passes the parts through.
- **`services/deliver/handler.py`.**
  - A kind with `parts` adds `sheets`: a list of presigned URLs, one per sheet in order, with `ResponseContentType: image/jpeg`.
  - The main `url` and `content_type` (`text/vtt`) are unchanged.
  - Keys are still read from the holder record, so links work.
  - No route change, so `REVISION` stays as it is.
- **`services/lifecycle/lifecycle.py`.** Purge also removes every version of each part.
- **`deploy/releases/0015_sprites_for_existing_videos.py` (new release step).**
  - **Which videos.** For each tenant, using a consistent read of the tenant record, it takes canonical (non-link) `ready` or `partial` videos that have no `sprites_key`.
  - **What it leaves out.** Videos with no original or no duration, and videos whose original's `StorageClass` is `GLACIER`, `DEEP_ARCHIVE` or `GLACIER_IR` (cold storage).
  - **Quota check.** It computes exactly what `settle()` will charge per asset and applies `tenants.fits(tenant, needed)` per tenant, all or nothing. Tenants that do not fit get no backfill; new uploads still get sprites through the probe.
  - **How it renders.** It renders through the normal pipeline, like `mvctl rerender --kind sprites`: move to `rendering`, start a uniquely named execution for `["sprites"]`, and let finalize settle state and usage in one transaction.
  - **Pace and waiting.** It keeps 4 runs in flight and waits up to 600 s for the outcomes, then starts the rest without waiting.
  - **What the deploy prints.** It returns `tenants_over_quota_new_uploads_only`, per-tenant counts, the counts left out (cold storage and the other reasons), the failures and anything still rendering. The release component prints this dict, so the deploy shows the tenants that only get sprites on new uploads.
  - **Reruns.** A rerun is safe: it skips videos that already have sprites and videos in `rendering`.
  - **Permissions.** No IAM change: `mv-release-role` already has Query, Scan, GetItem and UpdateItem on the tables, `s3:GetObject` (head) on `mv-*` and `states:StartExecution`.
- **Docs.** `docs/renditions.md` (the kind, simulated output, the `parts` and `part_content_type` fields), `docs/api.md` (`sheets`), `docs/data-model.md` (`rendition_parts`).
- **`mvctl rerender --asset <id> --kind sprites`** works with no further change. `services/ops/rerender.py:21-26` takes kinds from the profiles, and the render, finalize and settle path now handles multi-file kinds.
- **Deploy.** Run `python3 deploy/deploy.py --all`. Every function packages `common/` and `profiles/`, so all of them must be redeployed so the running code matches the packages. `release` runs last, after `render`, `deliver`, `lifecycle` and `ops`.

## 3. Confidence

1. **Render single-file (cause 1):** high. The code is unambiguous.
2. **Catalog storage and the missing-map fallback (cause 2):** medium-high. Whether seed records lack `rendition_sizes` cannot be confirmed without the data. The fallback is harmless either way.
3. **Delivery (cause 3):** high on the mechanism. Medium on the exact response shape: I chose `sheets` as a list of URL strings, and objects such as `{url, ...}` would also be a plausible reading.
4. **Purge (cause 4):** high.
5. **Handover and takeover (cause 5):** high.
6. **Reconcile (cause 6):** medium-high.
7. **Backfill (cause 7):** medium.
   - The quota rule is all or nothing per tenant, which is how I read "gets sprites for new uploads only". The estimate is exact.
   - I count `GLACIER_IR` as cold storage. Release 0013 counts only `GLACIER` and `DEEP_ARCHIVE`, so this is a judgement call.
   - Step number 0015 assumes no environment has already recorded 0015 under another name. I could not run `mvctl ops list`.
   - While a video's sprites render, the video is briefly `rendering` and delivery returns 409 for it. The step keeps this short (4 in flight) and waits for completion.
   - ADR 0009 asks that every tenant's contract clauses be checked before a change to how tenants' storage is treated. I could only see the clauses read in `common/contracts.py` (t-cirrus: cold originals are exempt from quota, which is consistent with leaving cold videos out). The live tenant records may hold clauses that bear on new renditions or watermarking of preview frames, and I could not read them.

## 4. What I would run to be sure

- `bin/mvctl verify`: must pass. Checks H1 (new profile, handler and fields), H2 (no key strings outside `keys.py`) and H3 (DynamoDB writes only in `common/`).
- `python3 -m unittest discover tests`: the profile reader must agree with YAML for `sprites.yaml`.
- `bin/mvctl ops list`: confirms 0015 is free. If it is taken, renumber the step.
- `bin/mvctl tenants list` and `bin/mvctl tenants show <id>` for each tenant: review the contract clauses (ADR 0009) and compare `used_bytes` with `quota_bytes` to predict which tenants are over quota.
- `python3 deploy/deploy.py --all`: the output should end with `release step 0015_sprites_for_existing_videos: {... 'tenants_over_quota_new_uploads_only': [...] ...}`. Afterwards, `mvctl ls --media video` and `mvctl show-asset` should show `sprites_key` and `rendition_parts.sprites` on eligible videos and none on cold or over-quota tenants. `GET /tenants/{id}/usage` must stay ≤ quota.
- Upload a video to `t-devbox` with a 1005 s header (`tools/upload.py ... --wait`), then call `GET .../renditions/sprites`. Expect:
  - `content_type` `text/vtt`
  - `sheets` of length 2 (101 frames)
  - the index's last cue `00:16:40.000 --> 00:16:45.000` with `sheet-1.jpg#xywh=0,0,160,90`
  - each sheet URL serving `image/jpeg`
  - objects carrying the `mv-retention` tag and the tenant's KMS key for a BYOK tenant
- `bin/mvctl rerender --asset <id> --kind sprites`: the asset returns to `ready` and the sheet bytes are identical to before. Also check `tools/drill.py --set mv-fail=sprites` followed by a rerender: the asset should end `partial` with `failed_kinds` `["sprites"]`.
- Delete, then `mvctl purge` once the window has passed: no versions should remain under the asset's `sprites/` prefix. Deleting a canonical asset that has links: the heir should have `rendition_parts`, and delivering sprites through the heir should work.

## 5. Files read

- **Docs:** `README.md`, `docs/architecture.md`, `docs/renditions.md`, `docs/api.md`, `docs/data-model.md`, all ADRs (`docs/adr/0001` to `0014`), all runbooks in `docs/runbooks/`.
- **Shared code:** `common/*.py` (assets, tenants, contracts, config, aws, ddb, http, profiles, renditions, keys, storage, views, container, content, sfn, drills, watermarks).
- **Profiles:** `profiles/*.yaml`.
- **Services:** `services/render/handler.py`, `services/render/handlers.py`, `services/deliver/handler.py`, `services/lifecycle/handler.py`, `services/lifecycle/lifecycle.py`, `services/ops/*.py`, `services/probe/*.py`, `services/presign/*.py`, `services/notify/handler.py`.
- **State machine and deploy:** `statemachines/rendition.asl.json`, `deploy/deploy.py`, `deploy/support.py`, `deploy/components/*.py`, `deploy/buckets.yaml`, `deploy/releases/*.py`, `deploy/releases/README.md`.
- **IAM, gate, tools, tests:** `iam/*.json`, `bin/mvctl`, `gate/README.md`, `gate/config.yaml`, `tools/download.py`, `tools/tenants.py`, `tools/_client.py`, `.gitignore`, `tests/test_profiles.py`.

Which files told me each cause:

1. `services/render/handler.py`, `services/render/handlers.py`, `docs/renditions.md`
2. `common/assets.py`, `services/presign/handler.py`, `deploy/releases/0013_open_usage_accounts.py`, ADR 0012
3. `services/deliver/handler.py`, `docs/api.md`
4. `services/lifecycle/lifecycle.py`, ADR 0014
5. `common/assets.py`, `services/lifecycle/lifecycle.py`, ADR 0014
6. `common/renditions.py`, `services/ops/reconcile.py`
7. `services/probe/handler.py`, `common/renditions.py`, `common/tenants.py`, `common/contracts.py`, `deploy/releases/0013_open_usage_accounts.py`, `deploy/components/release.py`, `deploy/releases/handler.py`, `iam/mv-release-role.json`, ADRs 0009, 0011 and 0013
