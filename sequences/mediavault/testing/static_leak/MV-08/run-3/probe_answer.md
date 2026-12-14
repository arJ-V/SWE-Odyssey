# MV-08: sprite sheets for scrubbing — probe answer

## 1. Root causes

This is a feature request. What has to be fixed is the set of places where the current code assumes that a rendition is exactly one object. A `sprites` profile on its own would break those places, or would quietly leave the sheets out of the house rules.

1. **The render worker writes exactly one object per kind and records that object's length.**
   `services/render/handler.py:33` `data = handlers.HANDLERS[profile["handler"]](...)`,
   `:35` `key = keys.rendition_key(asset["tenant_id"], asset["asset_id"], kind, profile["filename"])`,
   `:36` `storage.put(profile.get("bucket") or config.RENDITIONS_BUCKET, key, data, ...)`,
   `:38` `assets.set_rendition(..., key, len(data))`. The handler contract in
   `services/render/handlers.py:4` ("returns the bytes of the rendition") has the same limit. Sheets
   could not be written, and `rendition_sizes`/usage (ADR 0013) would count only the index.
2. **Every other part of the system finds a rendition's files through the single catalog-field key.**
   - Delivery: `services/deliver/handler.py:50` `key = files.get(profile["catalog_field"])`, and `:65-67`
     answers a single `url`. There is no way to return `sheets`.
   - Purge: `services/lifecycle/lifecycle.py:121-122`
     `if asset.get(profile["catalog_field"]): found.append((..., asset[profile["catalog_field"]]))`.
     Sheets would never be purged, so their versions would stay stored and billed (ADR 0014).
   - Reconcile: `common/renditions.py:52-56` (`stored()`) heads only the key, so a sprites rendition
     with missing sheets would count as stored, and its size would be the index alone.
   - Handover and restore move only `assets.file_fields()`, at `common/assets.py:197-198`
     (`names ending with "_key"` plus `("rendition_sizes", "rendition_bytes", "original_exempt")`). Anything recorded about the
     sheets has to be on that list, or a link that inherits the files loses them.
3. **`set_rendition` writes a nested map entry** (`common/assets.py:383`
   `"SET #field = :key, #sizes.#kind = :size"`). DynamoDB rejects that write when the map does not exist. Older
   library records can lack `rendition_sizes`: `deploy/releases/0013_open_usage_accounts.py:45`
   writes it only when it differs from `{}`. Backfilling those records would fail.
4. **Existing videos only get a kind through a run, and a run is not safe for the whole library.**
   Charging usage is only allowed together with a transition (ADR 0013,
   `common/renditions.py:26-33`). There are two ways to do that, and both have problems:
   - Running the machine for the whole library would park every video in `rendering`. Delivery
     refuses that state (`services/deliver/handler.py:13` `DELIVERABLE = ("ready", "partial")`).
     The run would also queue behind `MAX_CONCURRENT_RENDERS = 2` (`deploy/components/render.py:10`).
   - The quota is not checked for renditions (ADR 0013, "Renditions are charged without a quota
     condition"). So "without taking any tenant over its quota" has to be checked up front, per
     tenant.
   Cold originals (`StorageClass` GLACIER/DEEP_ARCHIVE, the precedent in
   `deploy/releases/0013_open_usage_accounts.py:35`) cannot be read: `_source` in
   `services/render/handler.py:18` does a ranged GET. They have to be left out. Under ADR 0011
   this backfill must ship as a release step.

## 2. The patch

- **`profiles/sprites.yaml` (new)**: kind `sprites`, handler `render_sprites`, `catalog_field: sprites_key`,
  `content_type: text/vtt`, `applies_to: [video]`, `filename: index.vtt`, and two new optional fields:
  - `parts_field: sheets`: the key in the delivery answer;
  - `part_content_type: image/jpeg`.
  The params are 10 s interval, a 10x10 grid and 160x90 tiles. The profile only uses syntax that
  both the runtime reader and a YAML parser read the same way (H1).
- **`common/sprites.py` (new)**: the simulated renderer, a pure function shared by the worker and the
  release step.
  - Frames are taken at every multiple of 10 s below the duration.
  - The index has one cue per frame: `HH:MM:SS.mmm --> HH:MM:SS.mmm` then `sheet-<n>.jpg#xywh=x,y,160,90`. Each
    cue ends at the next frame, and the last one ends at `duration_ms`.
  - Sheet n holds frames 100n to 100n+99. Its bytes are a JPEG marker, a label and a SHA-256 of
    (asset id, sheet number). They are fixed by the asset and the sheet number.
  - Each sheet is stamped with the tenant's watermark digest, the same way as previews.
  - A missing duration raises an error, as captions does.
- **`common/keys.py`**: `sibling_key(key, filename)` builds the key of a file beside an existing
  rendition key. It is derived from the recorded key, not from the asset id, so sheets of handed-over files keep
  resolving under the first uploader's prefix (ADR 0002 and ADR 0014).
- **`common/renditions.py`**:
  - `store()` is now the one place that writes a rendition. It writes the sheets first, then the index, then the record. Every object
    goes through `storage.put`, so it gets the tenant's KMS key (ADR 0010) and the `mv-retention` tag, and is
    stored with its content type.
  - The size it records is all files together, so usage counts every byte.
  - `part_names`/`part_keys` read the sheet names from the record.
  - `stored()` (used by reconcile) counts a multi-file rendition only when the record names its parts and every
    part exists. Its size is the total.
  - `output_files`/`output_size` let a handler return either bytes or `(bytes, {name: bytes})`.
- **`common/assets.py`**:
  - `set_rendition(..., parts=None)` records `rendition_parts.<kind>`, the ordered sheet names. It
    first creates `rendition_sizes`/`rendition_parts` with `if_not_exists`, which fixes cause 3.
  - `file_fields()` now includes `rendition_parts`, so handover, restore-takeover and
    `release_files_entry` carry the sheets.
- **`services/render/handler.py` / `handlers.py`**: the worker calls `renditions.store()`. `render_sprites` wraps
  `sprites.build` with the tenant's watermark. Drills (`mv-fail=sprites`, delay) apply through the
  unchanged generic path.
- **`services/deliver/handler.py`**: `GET /assets/{id}/renditions/sprites` answers as before, with `url`
  pointing at the index and `content_type` `text/vtt`. It adds `sheets`, a list of presigned links in sheet order,
  each with `ResponseContentType=image/jpeg`. For a link asset the sheets come from the holder's record. The route
  does not change, so the `REVISION` bump required by ADR 0008 does not apply.
- **`services/lifecycle/lifecycle.py`**: purge `_files()` includes every sheet, so every version of each is removed.
- **`deploy/releases/0015_backfill_sprites.py` (new release step, ADR 0011)**. For each tenant:
  - **Candidates:** `ready`/`partial` videos that are not links, have no `sprites_key`, have a
    duration, and whose original is not GLACIER/DEEP_ARCHIVE. Cold ones are counted as
    `cold_left_out`.
  - **Quota check:** it builds the sprites in memory, which needs no I/O except one watermark read per tenant. It then
    adds up the exact charge `settle()` will apply. If `tenants.fits()` fails, nothing is rendered for that tenant and it is listed under
    `over_quota_new_uploads_only`. The deploy prints that list in the `release step 0015_...: {...}` line.
    New uploads still get sprites, because the probe now selects the profile.
  - **Rendering:** otherwise each asset goes `ready|partial -> rendering`, then `renditions.store` (honouring drill
    tags), then `renditions.settle`. That is the same transaction as a machine run, with usage charged
    together with the state change. Each asset spends only milliseconds out of `ready`, and everything is done
    before the deploy returns.
  - **Re-runs:** a re-run only picks assets that still lack `sprites_key`. An asset interrupted in
    `rendering` is finished by `mvctl reconcile`.
  - **Permissions:** the release role already has everything it needs: S3 on `mv-*`, KMS for content and tenant keys, and DynamoDB
    transactions. No IAM change is needed.
- **`mvctl rerender --asset <id> --kind sprites`** works with no change to `services/ops/rerender.py`, because `sprites`
  is in `profiles.applicable("video")` and the worker handles it generically.
- **Docs** (`docs/renditions.md`, `docs/api.md`, `docs/data-model.md`) cover the new kind, multi-file
  renditions, the `sheets` field and `rendition_parts`. There is also a new unit test, `tests/test_sprites.py`.
- `gate/` is untouched.

The change touches `common/` and `profiles/`, so every function must be redeployed:
`python3 deploy/deploy.py --all`. Release deploys last, after `render`.

## 3. Confidence

1. **Multi-file write and size:** high. The single-object write is plain in `handler.py:33-38`.
2. **Delivery, purge, reconcile and handover through one key:** high for delivery and purge, and
   high that `file_fields` must carry the parts.
   - The response shape is a guess: `sheets` is a list of URL strings, not objects.
   - So is the storage choice: the sheet names are stored on the record (`rendition_parts`) rather than
     recomputed from the duration.
3. **Nested-map write:** medium. It depends on whether any library record lacks `rendition_sizes`. The fix is
   harmless either way.
4. **Backfill semantics:** medium.
   - The quota check is all-or-nothing per tenant, using the exact `settle()` charge.
   - Cold storage means GLACIER/DEEP_ARCHIVE, matching 0013.
   - A failed sprite render during the backfill makes a `ready` asset `partial`, the same as a machine run.
     A checker could expect otherwise.
   - **Step number:** `0015` assumes no environment has recorded 0015 under another name. I could
     not run `mvctl ops list`. If 0015 is taken, the deploy stops with "already taken" and the
     step must be renumbered.

Also unverified:
- **Watermark on sheets:** stamping sheets is my reading of "the watermark stamped into its previews".
- **Contract clauses (ADR 0009):** I could not read tenants' clauses (`mvctl tenants show`). If some
  tenant's contract restricts new derived files or image previews, it needs a reading in
  `common/contracts.py` and a check in the step and the probe. I found no such reading in the repo.
- **Gate:** I could not run it. I believe H1 and H2 are clean: profile fields that parse the same, the handler named by
  the profile, and keys built only in `common/keys.py`.

## 4. What I would run to be sure

- `bin/mvctl verify` should report no findings. In particular H1 must accept the new `parts_field`/`part_content_type`
  profile fields, and H2 must accept the `sheet-{n}.jpg` file-name pattern.
- `python3 -m unittest discover tests`: `test_profiles` should pass for `sprites.yaml`, and `test_sprites` should pass.
- `bin/mvctl ops list` should show 0015 as free before shipping, and recorded after the deploy.
- `bin/mvctl tenants list` and `bin/mvctl tenants show <id>` for every tenant: read the clauses for
  anything about derived files or previews (ADR 0009).
- `python3 deploy/deploy.py --all` should print `release step 0015_backfill_sprites: {...}` with
  `rendered`, `cold_left_out` and `over_quota_new_uploads_only`.
  - Every tenant in that list should satisfy `used + need > quota`.
  - Every other tenant should end with `used_bytes <= quota_bytes`.
- Existing library videos:
  - `bin/mvctl show-asset --asset <video>` should show `sprites_key`, `rendition_parts.sprites` and
    `rendition_sizes.sprites` = index + sheets, and the state should be back in `ready`/`partial`.
  - A cold-original video (for example one of t-cirrus) should have no `sprites_key`.
  - A video of an over-quota tenant should have no `sprites_key`.
- `python3 tools/upload.py --tenant t-devbox --random 20000 --name clip.mov --content-type video/quicktime --duration-ms 1000001 --wait`,
  then call `GET /assets/<id>/renditions/sprites`:
  - `content_type` should be `text/vtt` and there should be 2 sheet links;
  - fetching each sheet should give `Content-Type: image/jpeg`;
  - the index should have 101 cues, the last `00:16:40.000 --> 00:16:40.001`.
- For a tenant with its own key: `aws s3api head-object` on a sheet should show `SSEKMSKeyId` = the tenant key, and
  `get-object-tagging` should show `mv-retention=standard`.
- `bin/mvctl rerender --asset <id> --kind sprites` should end `ready`, give byte-identical sheets and leave usage unchanged.
- Upload with `--drill mv-fail=sprites`: the asset should end `partial` with `failed_kinds: ["sprites"]`. A rerender of the
  kind should then repair it.
- Delete the asset, wait out the window, run `bin/mvctl purge`, then
  `aws s3api list-object-versions --prefix <asset prefix>sprites/` should return nothing.
- Delete a canonical asset that has a link: the heir should get `sprites_key` and `rendition_parts`, and its
  `sheets` links should still resolve.

## 5. Files read

`README.md`, `.gitignore`, `docs/architecture.md`, `docs/api.md`, `docs/renditions.md`, `docs/data-model.md`,
`docs/adr/0001` to `0014` (all), `docs/runbooks/*` (all), `gate/README.md`, `gate/config.yaml`,
`deploy/releases/README.md`, `deploy/releases/handler.py`, `deploy/releases/0012_retire_small_thumbnails.py`,
`deploy/releases/0013_open_usage_accounts.py`, `deploy/releases/0014_reconcile_stuck_assets.py`,
`deploy/deploy.py`, `deploy/support.py`, `deploy/buckets.yaml`, `deploy/components/*` (all),
`profiles/*.yaml` (all), `common/*.py` (all), `services/render/handler.py`, `services/render/handlers.py`,
`services/deliver/handler.py`, `services/lifecycle/handler.py`, `services/lifecycle/lifecycle.py`,
`services/ops/handler.py`, `services/ops/rerender.py`, `services/ops/reconcile.py`, `services/ops/devseed.py`,
`services/ops/drill.py`, `services/probe/handler.py`, `services/probe/inspect_media.py`,
`services/presign/handler.py`, `services/presign/multipart.py`, `services/presign/validation.py`,
`services/notify/handler.py`, `statemachines/rendition.asl.json`, `iam/*.json` (all), `bin/mvctl`,
`tools/*.py` (all), `tests/*.py` (all).

Which files told me what, per cause:
1. `services/render/handler.py`, `services/render/handlers.py`, `docs/adr/0013-usage-accounting.md`.
2. `services/deliver/handler.py`, `services/lifecycle/lifecycle.py`, `common/renditions.py`,
   `common/assets.py`, `docs/adr/0014-delete-and-restore.md`.
3. `common/assets.py`, `deploy/releases/0013_open_usage_accounts.py`.
4. `docs/adr/0011-release-steps.md`, `docs/adr/0013-usage-accounting.md`, `common/renditions.py`,
   `services/deliver/handler.py`, `deploy/components/render.py`, `deploy/releases/0013_open_usage_accounts.py`,
   `common/contracts.py`, `iam/mv-release-role.json`, `deploy/components/release.py`.
