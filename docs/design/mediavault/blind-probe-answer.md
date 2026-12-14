# Blind-plan probe answer: mediavault v2 (fresh agent, no repo, 2026-12-06)

I used no tools, as asked. Below is one plan per ticket, written from the description alone. Each section gives ranked risks, what to check in the live system, the data rules, and the change to ship.

# MV-03: Retire `thumb_small` and `mv-legacy-thumbs`

## 1. Root causes and risks, ranked
1. **The bucket still holds files other than thumbnails.** A tenant's `watermark` (bucket and key) may point into `mv-legacy-thumbs`, or a first-release record may have a non-thumb `<kind>_key` there. Deleting the bucket would break previews or delivery that work today.
2. **The catalog stores `thumb_small` in more than one form:**
   - `thumb_small_key`
   - `rendition_sizes.thumb_small`
   - its share of `rendition_bytes`
   - `failed_kinds` containing `thumb_small`, which can leave assets `partial` only because of it
   - possibly differently named fields on early-2024 records
3. **The usage report's drop is not exact.** It depends on what the nightly report reads:
   - If it sums the catalog, the drop equals the rendition bytes I subtract.
   - If it lists buckets, the drop also includes noncurrent versions and delete markers.
4. **In-flight renders write a `thumb_small` after the cleanup**, from `RenditionMachine` executions started before the deploy.
5. **Leftover grants and consumers:**
   - IAM statements (watch for wildcards such as `mv-legacy-*`)
   - the bucket policy and queue policy
   - the Lambda event source mapping on `legacy-thumbs-events` and any dedicated DLQ
   - the notification config
   - export manifests, search documents and the simulated edge cache, which may hold `thumb_small` entries that would serve 200 instead of 410
6. **A versioned bucket cannot be deleted until it is truly empty:** all versions, all delete markers and all open multipart uploads.

## 2. Checks in the live system before shipping
- **Find every reference into `mv-legacy-thumbs` that is not a thumbnail.** Scan `tenants` for `watermark.bucket == "mv-legacy-thumbs"`. Scan `assets` for any `*_key` field resolving there other than `thumb_small_key`. This finds the data that must move before the delete.
- **Inventory the bucket.** List all versions, grouped by key-grammar kind; any key that is not `.../thumb_small/...` is a migration candidate.
- **Inventory the catalog.** Scan `assets` for any attribute name containing `thumb_small` or `thumbSmall`, for `failed_kinds` containing it, and for whether `rendition_bytes == sum(rendition_sizes)` holds per record. This decides whether I subtract or recompute.
- **Read the nightly usage report code** to see whether it uses the catalog or storage listings, and snapshot per-tenant report values before the change.
- **Look for strays:** any `thumb_small` objects under `mv-renditions` (an older code path).
- **List IAM, bucket, queue and KMS key policies** that reference either ARN, plus the event source mappings on the queue.
- **Count running `RenditionMachine` executions** at deploy time.

## 3. Data rules
- **Thumbnail field:** a record field is a thumbnail field when its name is `thumb_small_key`, the `thumb_small` entry of `rendition_sizes`, or the `thumb_small` element of `failed_kinds`. Also included are any legacy aliases found by the scan.
- **Removed bytes per asset:**
  - `removed(a) = rendition_sizes["thumb_small"]` if present.
  - Otherwise it is the `ContentLength` of the current version at `thumb_small_key`, read before deletion.
  - Then `rendition_bytes' = rendition_bytes - removed(a)`.
  - I subtract rather than recompute, so no unrelated drift shows up in the report.
- **Assets that were `partial` only because of `thumb_small`:** if `state == partial` and `failed_kinds` becomes empty, the asset goes `partial -> ready` through `transition()`. No `asset.ready` webhook is sent, because nothing new happened for the client.
- **Objects to delete:**
  - every version and delete marker whose key matches `tenants/*/assets/*/thumb_small/*` in any bucket
  - every object in `mv-legacy-thumbs`, but only after non-thumb objects have moved
- **Objects to move first:** an object in `mv-legacy-thumbs` that is not `thumb_small` and is referenced by a live record (a watermark or other key) is copied to a live bucket. It keeps its bytes (SHA-256 verified) and its tenant KMS key. The record is repointed before the bucket is deleted. For watermarks this is a tenant-config location; for asset kinds it is the key built by `keys.py`.
- **Delivery:**
  - Unknown asset or another tenant's asset: 404, as today.
  - Otherwise, if `kind in retired.yaml`: 410, checked before any rendition-field lookup and before the edge cache.
  - Every other kind is unchanged.

## 4. The change to ship, in order
1. **Profiles:** delete `profiles/thumb_small.yaml` and add `profiles/retired.yaml` listing `thumb_small`. Code reads retired kinds from that file and never hardcodes the string, so the verify gate passes without changing its configuration.
2. **`mv-render` and `RenditionMachine`:** the profile list no longer contains it.
3. **`mv-deliver`:** returns 410 for retired kinds, and the edge cache checks the retired list before lookup.
4. **Consumers:** export, search indexer, portal, share links and webhook payloads drop `thumb_small` handling.
5. **Infra definitions in `deploy.py`:** remove the bucket, queue, notification, event source mapping and every IAM, bucket-policy and queue-policy statement for them. A fresh `--all` then never creates them.
6. **Ops step `deploy/ops/NNN_retire_thumb_small.py`,** recorded in `ops_applied` and safe to re-run:
   1. wait for in-flight executions to finish
   2. move non-thumb objects and repoint their records
   3. clean catalog records with a `version` condition
   4. delete stray `thumb_small` versions in other buckets
   5. empty `mv-legacy-thumbs` (all versions, markers and multipart uploads), remove its notification config and policy, then delete it
   6. delete the event source mapping, the queue and any dedicated DLQ
   7. invalidate edge-cache entries for `thumb_small`

   On a new environment every sub-step finds nothing and does nothing.
7. **Release:** `deploy.py --all` deploys code before ops steps, then `mvctl verify`. Afterwards I check that the next report's per-tenant delta equals the sum of `removed(a)`, plus legacy-version bytes if the report is storage-based.

# MV-05: Tenant storage quotas

## 1. Root causes and risks, ranked
1. **The nightly job overwrites `used_bytes`** and would erase any ledger. That job is why the value is neither current nor right today.
2. **The backfill races live uploads.** Resetting and recomputing while new uploads add bytes causes double counting or lost counts.
3. **Counting the wrong bytes:**
   - the client-declared `size_bytes` instead of the bytes that actually arrived
   - noncurrent versions or orphan uploads
   - renditions of failed kinds
   - a stale `rendition_bytes`
   - linked assets counted twice
4. **Contract clauses are free-form text,** so the exclusions cannot be machine-parsed reliably.
5. **Concurrent arrivals overshoot the quota** if the arrival check is a read-then-write.
6. **SQS redelivery counts the same asset twice.**

## 2. Checks in the live system before shipping
- **Code:** who writes `tenants.used_bytes` (the nightly job), and what billing reads.
- **Assets:** whether stored `size_bytes` matches a HEAD of the original's current version, and how often originals have more than one version.
- **Rendition sizes:** whether `rendition_sizes` matches a HEAD of each `<kind>_key`.
- **Every distinct `contract.clauses` text,** to be turned into structured rules and reviewed with sales and legal.
- **Value types** of `quota_bytes` (Decimal, string or missing), and whether any tenant has 0.
- **The largest tenant's asset count,** which confirms the usage endpoint must read the counter and never scan.

## 3. Data rules
- **Original bytes:** the asset's original counts when `state in {probed, rendering, ready, partial}`, or when the asset is `failed` with `failure_reason != quota_exceeded` (its original is still stored). Its size is the `ContentLength` of the current version of `original_key`, captured at probe time. It is never the declared size.
- **Rendition bytes:** these count when `state in {ready, partial}`. The total is the sum over profile kinds `k` that have a `<k>_key`, are not in `failed_kinds` and are not retired, of the HEAD-verified size.
- **Linked assets:** if `linked_to` is set, the asset's contribution is 0.
- **Assets that never count:** `state == uploaded`, and `failed` with `quota_exceeded`.
- **Objects that never count:** noncurrent versions, orphans, unfinished multipart uploads, and objects no record points to.
- **Contract exclusions:** clauses become a reviewed, structured `usage_exclusions` in repository config, e.g. `{kinds: [...], media_types: [...], storage_classes: [...]}`. An object is excluded when it matches any entry. I expect most clauses to be "renditions do not count" or "kind X does not count".
- **Counted bytes:** `counted_bytes(a) =` original plus renditions, after exclusions.
- **The invariant:** `tenant.used_bytes == sum(counted_bytes)` over the tenant's assets.
- **POST check:** answer `413 quota_exceeded` when `used_bytes + size_bytes > quota_bytes`; an exactly full quota is accepted.
- **Arrival check:**
  1. Dedupe runs first; a linked asset adds 0 and always fits.
  2. Otherwise, one transaction does the asset transition with its `version` condition, sets `counted_bytes`, and ADDs to the tenant under the condition `used_bytes + actual <= quota_bytes`.
  3. If that condition fails: transition to `failed` with `quota_exceeded`, delete every version and delete marker of the original, and do not render. Usage does not change.
- **Renditions** are added when the asset moves to `ready` or `partial`, and are not quota-blocked.

## 4. The change to ship, in order
1. **`common/usage.py`:** one function, `recount(asset)`. It computes `counted_bytes`, takes the delta from the stored `counted_bytes`, and writes it in a DynamoDB transaction with the `version` condition. Every ledger write goes through it, so redelivery is idempotent.
2. **Probe, render completion and dedupe** call it. Ledger writes also require `tenant.ledger_initialized = true`; until then they skip the ledger, and the backfill picks the asset up.
3. **`POST /assets`:** the 413 pre-check.
4. **Usage endpoint:** `GET /tenants/{id}/usage` on PortalAPI. It reads only the tenant record. A mismatched `X-Tenant-Id` gets 403.
5. **Nightly report:** it stops writing `used_bytes`, reads the ledger, and logs drift to its own field.
6. **Ops step:**
   1. per tenant, set `used_bytes = 0` and `ledger_initialized = true`, conditioned on that flag not existing yet
   2. run `recount()` on every asset with HEAD-verified sizes; races with live writes resolve through the `version` conditions
   3. print a per-tenant comparison against the nightly value
7. **Release:** code first, then the ops step, then verify. I also run a concurrency test: N parallel uploads near the quota, then check that `used_bytes` equals a full recompute.

# MV-07: Delete, restore and purge

## 1. Root causes and risks, ranked
1. **Shared content.** Purging a target that other assets link to would delete bytes the linkers serve. Purging a linker must never follow its key fields into the target's prefix.
2. **Restore must be exact.** Same keys with no new versions, the previous state, and the same usage.
3. **Purge races restore** at the boundary of the window.
4. **Contract windows are free-form text.**
5. **Existing records may already be `deleted` without a `deleted_at`,** for example from support's manual fixes.
6. **Deleting an asset mid-render** lets a late render write files and attempt a state transition.
7. **Stale views.** The edge cache, search index and share links keep showing the asset.

## 2. Checks in the live system before shipping
- **Existing deletes:** count records already in state `deleted`, with and without `deleted_at`.
- **Contract windows:** read every clause about deletion or retention and convert it to seconds.
- **Link shape:** the distribution of `linked_to`, including how many linkers each target has and whether chains exist (A to B to C). This decides whether a GSI is needed.
- **Buckets:** which buckets hold objects under `tenants/<t>/assets/<id>/` (at least `mv-ingest` and `mv-renditions`).
- **Webhooks:** how they fire today, so delete and restore emit consistent events.

## 3. Data rules
- **Restore window:** `window(t) = max(restore_window_sec, contract_window_sec(t) or 0)`, where `restore_window_sec` is 120 here. The contract only extends the window; a shorter contract value is ignored.
- **Restore deadline:** at delete time, store `deleted_at = now` and `restore_until = deleted_at + window(t)`.
- **Restorable:** `state == deleted and now <= max(restore_until, deleted_at + window(t))`.
- **Purgeable:** `state == deleted and now > that same bound`. Purge never runs early, even if a contract changes.
- **Existing deletes without a date:** at release, set `deleted_at = release_time` so their window starts then; nothing is purged at release.
- **What DELETE accepts:** any state except `uploaded`, `probed` and `rendering`, which get 409. Before deleting, `prev_state` is stored. Restore goes from `deleted` back to `prev_state`, removes `deleted_at` and `restore_until`, and keys are untouched.
- **Usage:**
  - A linker always counts 0.
  - A target's `counted_bytes(T)` keeps its bytes while `T.state != deleted`, or while any linker L with `L.linked_to == T` is not deleted.
  - Otherwise it is 0.
  - Deleting or restoring a linker also recounts its target in the same transaction.
  - Restore re-adds usage even past the quota; it is not blocked.
- **Purge order:**
  1. Claim the asset by setting `purging = true`, conditioned on `state == deleted`, an unchanged `version`, and an expired window. Restore is conditioned on `attribute_not_exists(purging)`.
  2. If live linkers exist, promote the oldest by `(created_at, asset_id)` to holder. Copy T's objects to the holder's prefix (via `keys.py`, same bytes and KMS key, SHA-256 verified) and repoint every linker's key fields, all before deleting.
  3. In every managed bucket, list object versions under `tenants/<t>/assets/<id>/` and delete every version, every delete marker and every multipart upload.
  4. Delete the record.
- **What purge deletes:** only objects under the purged asset's own prefix, never objects reached through its key fields.
- **Visibility:** list, GET, deliver, shares, search, portal and export all filter `state == deleted`. The response is 404, and edge cache entries are invalidated on delete.

## 4. The change to ship, in order
1. **New function `mv-lifecycle`:** `DELETE /assets/{id}` and `POST /assets/{id}/restore` on UploadAPI, plus `{"action":"purge"}`. Its IAM is scoped to version listing and deletion under `tenants/*/assets/*`.
2. **`mvctl purge`** invokes it.
3. **`transition()`** gains the edges `* -> deleted` and `deleted -> prev_state`.
4. **Ledger:** the `recount` rule for linked groups, plus a sparse GSI on `(tenant_id, linked_to)`.
5. **Consumers:** deliver, the share resolver, the indexer (remove on delete, re-index on restore), portal, export, the edge cache, and webhooks. `asset.deleted` fires on delete; `asset.ready` fires on restore when the restored state is `ready` or `partial`.
6. **Contracts:** a reviewed `contract_window_sec` in tenant config.
7. **Ops step:** backfill `deleted_at` for legacy deleted records and create the GSI.
8. **Order:** deploy, ops step, verify. Then test at the 120-second boundary: delete then restore, a purge just before and just after the window, a target deleted while its linkers live, and a linker purged.

# MV-08: Sprite sheets

## 1. Root causes and risks, ranked
1. **Wrong duration source.** Early records may store duration in seconds or leave it missing. Client `metadata.duration` may disagree with the probe.
2. **Off-by-one in frames and cues.** A frame placed exactly at the duration would make a zero-length cue, and the last cue's end time is easy to get wrong.
3. **The backfill pushes tenants over quota.** The per-tenant decision must be all-or-nothing, and concurrent uploads can still overshoot.
4. **Sprites are many files where other kinds are one.** Every consumer must handle all of them:
   - usage and the `rendition_sizes` total
   - KMS under the tenant's key
   - purge and restore by prefix
   - export, shares and the edge cache
   - pointer-only Step Functions output
   - rerender leaving stale sheets behind
5. **Cold storage is detected from the catalog** instead of the original's actual storage class.

## 2. Checks in the live system before shipping
- **The `duration_ms` distribution** for videos. Values under 1000 on long files mean the field holds seconds. Count missing values too.
- **Storage classes and lifecycle rules** on `mv-ingest` originals, read with HEAD.
- **Quota projection:** per-tenant `used_bytes + projected sprite bytes` against `quota_bytes`. The bytes are deterministic, so this is a dry run.
- **Profile schema:** whether the verify gate accepts a second content type field.
- **Rerender path:** that `mvctl rerender` validates kinds through profiles.

## 3. Data rules
- **Duration:** the probe-set catalog `duration_ms` is the source. If it is missing or not plausible, I re-probe the original header and write the value back. Client metadata is never used. If `duration_ms <= 0` after that, `sprites` goes into `failed_kinds` and the asset becomes `partial`.
- **Frames and sheets:**
  - The number of frames is `N = ceil(duration_ms / 10000)`, with frame k at `10000*k` ms for k from 0 to N-1, all strictly below the duration.
  - The number of sheets is `S = ceil(N / 100)`, numbered 0 to S-1.
  - Frame k sits on sheet `k // 100` at `i = k % 100`, with `x = (i % 10) * 160` and `y = (i // 10) * 90` (row-major).
- **The index file:**
  - It starts with `WEBVTT` and a blank line.
  - Cue k runs from `fmt(10000*k)` to `fmt(min(10000*(k+1), duration_ms))`, where `fmt` renders zero-padded `HH:MM:SS.mmm`.
  - Each cue's text is `sheet-<k//100>.jpg#xywh=x,y,160,90`.
- **Keys:** `keys.py` builds `tenants/<t>/assets/<id>/sprites/index.vtt` and `.../sprites/sheet-<n>.jpg`. `sprites_key` is the index's key. The record also stores `sprite_sheet_count = S`, so Step Functions output carries only the index key.
- **Size:** `rendition_sizes.sprites` is the index's bytes plus the bytes of every sheet.
- **Cold storage:** a video counts as cold when the HEAD `StorageClass` of the original's current version is `GLACIER`, `DEEP_ARCHIVE` or `GLACIER_IR`, and it has not been restored. `GLACIER_IR` is included as cold until the data shows otherwise.
- **Backfill eligibility:**
  - The asset is a video in state `ready` or `partial`, not deleted, with no `linked_to`, not cold, and without sprites yet.
  - Linked assets get the target's sprite keys as pointers and count 0.
  - A tenant qualifies when `used_bytes + sum(projected sprite bytes) <= quota_bytes`. Otherwise it gets none, and the deploy prints it in sorted order.
- **Backfill quota guard:** backfill ledger writes add their quota condition. If one fails mid-tenant, that tenant's backfilled sprites roll back and it is printed as over quota.
- **Rerender:** writes the new set, deletes every sheet numbered at or above the new S, and applies the size delta to the ledger.

## 4. The change to ship, in order
1. **`profiles/sprites.yaml`:** applies to video, with field `sprites_key`, content type `text/vtt`, a sheet type of `image/jpeg` (in the schema field the gate allows), and retention matching the other kinds.
2. **The sprites handler in `mv-render`:** deterministic bytes per (asset, sheet n), the tenant KMS key, and `ContentType` set on every object.
3. **`mv-deliver`:** the usual response with `content_type: text/vtt` plus `sheets`, one presigned link per sheet in order.
4. **Consumers:** the ledger, export, shares and the edge cache handle multi-file kinds. Purge and restore already work by prefix.
5. **`mvctl rerender --kind sprites`** goes through the generic profile path.
6. **Ops step:** the dry-run quota projection, then backfill through `RenditionMachine` with only the sprites profile, throttled to my local limit of 2 concurrent trials. It prints over-quota tenants and is recorded in `ops_applied`, so a second deploy re-renders nothing.
7. **Order:** deploy, then the ops step, then verify. Then spot checks on videos 9.9s, 10s, 1000s and 1001s long: the cue count, the last cue's end, and the sheet count.

# Shared release rules (all four tickets)
- Changes ship only through `deploy.py`; functions are never patched by hand, because the deployed code is compared with what the repository packages.
- `mvctl verify` passes without weakening the gate's configuration.
- Every data migration is a numbered, idempotent `deploy/ops/` step that does nothing on a fresh environment.
