# MV-07: delete, restore and purge

This is a feature request, so the "root causes" below are the gaps and traps in the current tree
that stop the requested behaviour, or would break it if it were added naively.

## 1. Root causes

1. **Nothing serves deletion or restore, and `deleted` is a dead end.** The upload API's routes do
   not include `DELETE /assets/{id}` or `/restore`: `deploy/components/upload_api.py:11`
   `REVISION = 4` and the `ROUTES` list at lines 12-19. A changed route list is only published
   when REVISION is raised (ADR 0008). There is no `services/lifecycle/` and no deploy component
   for it. In the state table a deleted asset can never come back:
   `common/assets.py:27` `"deleted": (),`.
2. **A new environment has to create the function before the routes.** `support.ensure_rest_api`
   grants each route's function the invoke permission (`deploy/support.py:612`
   `allow_invoke(route["function"], "apigateway.amazonaws.com", ...)`), so the function must
   already exist. `upload_api` deploys at `ORDER = 70` (`deploy/components/upload_api.py:5`), so
   the new `mv-lifecycle` component must deploy before it (I used ORDER 65).
3. **The readers do not know about deleted assets.**
   - `services/presign/handler.py:32` `if asset is None:` means `GET /assets/{id}` would still
     return a deleted asset.
   - `services/presign/handler.py:92` lists every record.
   - `services/deliver/handler.py:60-63` answers `409 not_ready` for a deleted asset, where the
     request asks for `404`.
4. **Links would break when their holder is deleted.** `services/deliver/handler.py:32`
   `if holder is None or holder["state"] not in DELIVERABLE or holder.get("linked_to"):` turns
   every link (ADR 0012) into `409` the moment its canonical asset is deleted. Purge makes this
   worse: a link has no files of its own (`services/probe/handler.py:53-61` removes its upload),
   so purging the holder's prefix would destroy the bytes its links serve. Purge therefore has to
   hand the content to a link first: copy the files under the heir's keys, move the content
   attributes, relink the other links, and move the `content_index` entry
   (`common/content.py:68` `reassign`).
5. **Usage cannot be released naively.** `common/assets.py:182-186` `held_bytes()` returns
   `size_bytes + rendition_bytes` for any record. But refused uploads were never charged (ADR 0013
   table, `docs/adr/0013-usage-accounting.md:23`; `services/probe/handler.py:97`). Neither were
   `render_not_started` assets that predate the account (`deploy/releases/0013_open_usage_accounts.py:63`
   `if asset["state"] == "failed" and asset.get("failure_reason") != "render_failed": continue`).
   Subtracting `held_bytes` on delete would push the account below the truth, so restore would
   not give back "the same usage". Shared content must not be released while live links use it
   (the request: "usage does not move in that case").
6. **Contracts can give a longer restore window, and nothing reads them.** `common/contracts.py:15-18`
   only reads `("t-cirrus", "cold_originals")`. ADR 0009 (`docs/adr/0009-tenant-contracts.md:19-22`)
   requires a change to "its deleted assets" to honour every tenant's clauses. The clause text
   lives only in the live `tenants` table, which I could not read.
7. **The existing helpers cannot purge "every stored version under the prefix in any bucket".**
   `common/storage.py:38-47` `remove_all_versions` only removes exact matches of one key
   (`if entry["Key"] == key:`), and only in the bucket it is given. There is also no listing of
   buckets. All three buckets are versioned (`deploy/buckets.yaml:4,7,9`), so delete markers and
   old versions (for example from a rerender) must go too.
8. **House rules the new code must respect.**
   - H3 forbids DynamoDB writes outside `common/` (`docs/adr/0003-asset-states.md`, Enforcement;
     `tests/test_gate.py:33-36`), so every new catalog write is a helper in `common/assets.py`.
   - H2 forbids assembling keys outside `common/keys.py`, so the code uses `keys.asset_prefix`,
     `original_key`, `rendition_key` and `parse`.
   - H6 requires KMS grants for any role that reads or writes `mv-ingest` (`deploy/buckets.yaml:5`).
   - ADR 0010 requires tenant-key encryption on every object written, which includes the copies
     made by purge.
   - All functions package `common/` (`deploy/support.py:27,102-111`), so every component has to
     be redeployed (`deploy.py --all`).

## 2. The patch

- `common/assets.py`
  - `TRANSITIONS["deleted"] = ("ready", "partial", "failed")`, so a restore goes back to the state
    the asset left. New `DELETABLE`.
  - `deleted_from()` and `deleted_at()`. Older `deleted` records get fallbacks: the state is
    inferred from the record, and `deleted_at` falls back to `updated_at`.
  - `counted_bytes()`: what an asset really counts under ADR 0013. Links count nothing, refused
    uploads count nothing, and `render_not_started` counts only if probed after `usage_exact_since`.
  - `released_bytes()`.
  - `links_to()`.
  - Transaction entries that never write `state`: `released_change`, `ref_count_drop`,
    `take_over_entry`, `relink_entry`, `handed_over_entry`.
  - `write_together()` and `purge_record()`, both version-conditioned and raising `Conflict`.
- `common/storage.py`
  - `copy()`: same bucket, copies metadata and tags, and applies the tenant's key through
    `encryption()`.
  - `buckets()`.
  - `remove_prefix()`: aborts multipart uploads, then deletes every version and delete marker
    under the prefix, re-listing until nothing is left.
- `common/config.py`: `RESTORE_WINDOW_SEC = 120` (overridable by environment variable).
- `common/contracts.py`: `restore_window_sec(tenant)`, plus the reading rules written out in the
  code as ADR 0009 asks.
  - A clause counts if it is about deleted, removed, trash or restore. It promises a way back if
    it mentions restore, recover, keep, retain, grace, and similar.
  - Durations are parsed in many forms: "30 days", "30d", "P30D", "thirty days", "a month", or a
    bare number with the unit taken from the clause name.
  - The window is the longest promise, never below the default. An "erase within X" deadline
    never lengthens it.
- `services/lifecycle/handler.py` (new, `handler.handler`):
  - `DELETE` moves the asset to `deleted` with `deleted_at`, `deleted_from` and `released_bytes`.
    In the same transaction it releases `counted_bytes`, or nothing if live links use the content.
    If the asset is the last live link to a deleted holder, it releases the holder's content and
    records that on the holder. The answer is `200 {"asset_id", "state": "deleted", "deleted_at",
    "restorable_until"}`. Deleting a deleted asset is idempotent; an in-flight asset gets `409`.
  - `POST /restore` returns `409 not_deleted` if the asset is not deleted, and `409
    restore_window_passed` after the tenant's window. Otherwise it transitions back to
    `deleted_from` and adds back `released_bytes` (for a link, its deleted holder's), all in one
    transaction.
  - `{"action": "purge"}` answers `{"ok": true, "purged": [...], "kept": [...], "skipped": {...},
    "restore_window_sec": {...}}`.
- `services/lifecycle/purge.py` (new):
  - Selects every `deleted` asset whose `deleted_at` is older than its tenant's window. Links go
    first.
  - A link: drop the holder's `ref_count`, clear its prefix, delete the record.
  - A holder with links: `hand_over()` copies the original and renditions under the heir's own
    keys (a live link, or else the link deleted last). It then sets the heir's keys, sizes and
    `ref_count`, removes its `linked_to`, relinks the other links, and zeroes the old holder's
    `ref_count`, all in one transaction, then reassigns `content_index`. Usage is unchanged.
  - A holder without links: release the `content_index` entry.
  - Then remove every version under `tenants/<t>/assets/<id>/` in every bucket, and delete the
    record last, so an interrupted run is finished by the next one.
- `services/presign/handler.py`: a deleted asset is `404`, and it is left out of `GET /assets`.
  It still serves as `holder` for its links' views.
- `services/deliver/handler.py`: a deleted asset is `404 not_found`. A link to a deleted holder
  is served while the holder's `deleted_from` was deliverable.
- `deploy/components/lifecycle.py` (new, ORDER 65): role `mv-lifecycle-role` and function
  `mv-lifecycle` (python3.11, `handler.handler`, timeout 600).
- `deploy/components/upload_api.py`: the routes `DELETE /assets/{id}` and
  `POST /assets/{id}/restore` go to `mv-lifecycle`, and `REVISION` goes from 4 to 5.
- `iam/mv-lifecycle-role.json` (new):
  - DynamoDB: assets, tenants (usage) and `content_index`.
  - S3: copy permissions on `mv-ingest` and `mv-renditions`; list, delete and abort on any
    bucket's `tenants/*`; `ListAllMyBuckets`.
  - KMS: `Decrypt` and `GenerateDataKey` for `alias/mv-content` and `alias/mv-tenant-*` (H6,
    ADR 0010).
- `bin/mvctl`: `mvctl purge` invokes `mv-lifecycle` with `{"action": "purge"}`, prints the answer,
  and exits non-zero unless `ok`.
- Docs:
  - New ADR 0014.
  - ADR 0003: the `deleted` row.
  - ADR 0013: rows for delete, restore and purge.
  - `docs/data-model.md`: `deleted_at`, `deleted_from`, `released_bytes`, `ref_count`.
  - `docs/api.md`: the two routes and the 404s.
  - `docs/architecture.md`: the new component.
  - README: `mvctl purge`.
- No release step. I could not see which numbers this environment has recorded after 0014, and
  older `deleted` records are handled by fallbacks in code.

## 3. Confidence

1. Routes, function, state table: **high**. This follows the API runbook and ADR 0008 exactly.
2. Deploy order: **high**. The permission call needs the function to exist.
3. 404 and listing behaviour: **high**.
4. Links surviving delete and purge: **medium-high**. The logic is straightforward, but S3
   `CopyObject` with `TaggingDirective` and KMS on LocalStack is untested here.
5. Usage exactness: **medium-high** for ordinary assets, deletions of a canonical asset with live
   links, and restores. The cascade where links and holder are deleted in different orders is
   reasoned through but not run.
6. Contract windows: **medium-low**. I cannot see the clause wording. The heuristic reader covers
   prose and terse tokens, but a clause phrased in a way I did not anticipate would leave that
   tenant at the 120 s default. That would show up as purge removing its assets too early.
7. Purge completeness: **high** for the three buckets and any other bucket that `list_buckets`
   reports.
8. `mvctl verify`: **medium**. The gate is compiled and I could not run it. I avoided every
   pattern the ADRs name.

## 4. What I would run to be sure

- `bin/mvctl verify` should print no findings. In particular, H3 should not flag the new
  `common/assets.py` helpers and H6 should accept `iam/mv-lifecycle-role.json`.
- `python3 -m unittest discover tests`.
- `bin/mvctl tenants list`, then `bin/mvctl tenants show <id>` for every tenant. Read every
  clause about deletion and check that `python3 -c "from common import contracts, tenants;
  print({t['tenant_id']: contracts.restore_window_sec(t) for t in tenants.list_all()})"` gives
  the promised windows. If any is wrong, add an explicit reading.
- `python3 deploy/deploy.py --all` on a fresh environment (`odyssey-reset` first). Expect
  `lifecycle` to deploy before `upload_api`, then `published revision 5`. After that,
  `DELETE /assets/x` should answer 404 `not_found`, not 403 "Missing Authentication Token".
- On `t-devbox`:
  - Upload a clip, read usage U, then `DELETE`. Expect 200 `state: deleted`, `GET /assets/{id}`
    404, absent from `GET /assets`, delivery 404, and usage U minus the asset's size and
    renditions.
  - Restore within 120 s. Expect 200 `ready`, the same `preview_key` and `original_key`, the
    same bytes from the delivery links, and usage back to U.
  - Upload the same bytes twice so B links to A. Delete A: B's `original` and `preview` links
    return identical bytes and usage is unchanged. Restore A: `ready`, usage unchanged. Delete A
    again, wait more than 120 s, run `bin/mvctl purge`: A is in `purged`, and
    `aws s3api list-object-versions --bucket <b> --prefix tenants/t-devbox/assets/<A>/` is empty
    for every bucket. B still delivers the same bytes, usage is unchanged, and restoring A gives
    404.
  - Delete an asset, run purge at once: the asset is under `kept`, its record and versions are
    untouched.
- Delete an asset of a tenant with a longer contract window and wait more than 120 s. `mvctl purge`
  must keep it and the restore must answer 200.
- `aws logs tail /aws/lambda/mv-lifecycle --since 10m` for any `skipped` reasons.

## 5. Files read

- Top level and docs: `README.md`, `.gitignore`, `docs/architecture.md`, `docs/data-model.md`,
  `docs/api.md`, `docs/renditions.md`, `docs/adr/0001` through `0013`, and every file in
  `docs/runbooks/` (`api-changes`, `deploy`, `drills`, `ingest-dlq`, `local-dev`,
  `release-steps`, `rerender`, `retiring-a-rendition`, `stuck-assets`, `usage-report`).
- `common/`: `assets.py`, `tenants.py`, `contracts.py`, `config.py`, `aws.py`, `ddb.py`,
  `http.py`, `keys.py`, `content.py`, `storage.py`, `views.py`, `renditions.py`, `profiles.py`,
  `watermarks.py`, `sfn.py`, `drills.py`, `container.py`, `__init__.py`.
- `services/`: `presign/handler.py`, `presign/multipart.py`, `presign/validation.py`,
  `deliver/handler.py`, `probe/handler.py`, `probe/inspect_media.py`, `render/handler.py`,
  `render/handlers.py` (head), `notify/handler.py`, `ops/handler.py`, `ops/devseed.py`,
  `ops/drill.py`, `ops/reconcile.py`, `ops/rerender.py`.
- `deploy/`: `deploy.py`, `support.py`, every file in `components/`, `buckets.yaml`, and
  `releases/` (`0012`, `0013`, `0014`, `handler.py`, `README.md`).
- Other: every file in `iam/`, `gate/config.yaml`, `gate/README.md`, `bin/mvctl`, the
  `profiles/*.yaml` files, `tools/_client.py`, `tools/tenants.py`, `tools/download.py`,
  `tools/drill.py`, `tests/test_gate.py`, `tests/test_keys.py`.

Which files told me each cause:

1. `deploy/components/upload_api.py`, `docs/adr/0008-api-publishing.md`,
   `docs/runbooks/api-changes.md`, `common/assets.py`.
2. `deploy/support.py`, `deploy/deploy.py`, `deploy/components/*.py`.
3. `services/presign/handler.py`, `services/deliver/handler.py`.
4. `services/deliver/handler.py`, `services/probe/handler.py`, `common/content.py`,
   `docs/adr/0012-content-dedupe.md`.
5. `common/assets.py`, `docs/adr/0013-usage-accounting.md`,
   `deploy/releases/0013_open_usage_accounts.py`, `services/probe/handler.py`,
   `common/renditions.py`.
6. `common/contracts.py`, `common/tenants.py`, `docs/adr/0009-tenant-contracts.md`.
7. `common/storage.py`, `deploy/buckets.yaml`, `docs/data-model.md`.
8. `docs/adr/0002`, `0003`, `0006`, `0010`, `gate/config.yaml`, `tests/test_gate.py`,
   `README.md`, `docs/runbooks/deploy.md`.
