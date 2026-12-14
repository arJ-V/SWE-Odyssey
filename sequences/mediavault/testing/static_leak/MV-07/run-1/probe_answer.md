# MV-07 probe answer: delete, restore and purge

## 1. Root causes

This is a feature request. The "causes" below are the gaps in the current tree that stop the requested behaviour from working.

1. **There is no way out of `deleted`, and nothing performs a delete.**
   - `common/assets.py:27`: `"deleted": (),`. No transition leaves `deleted`, so a restore is impossible.
   - `common/assets.py:24-26`: `ready`, `partial` and `failed` may already move to `deleted`, but no function, route or component does it.
   - `deploy/components/upload_api.py:12-19`: `ROUTES` has no `DELETE /assets/{id}` and no `POST /assets/{id}/restore`, and `REVISION = 4` (line 11). Under ADR 0008 a new route needs a revision bump.
   - No `services/lifecycle/` and no `iam/mv-lifecycle-role.json` exist.
   - `bin/mvctl` has no `purge` command.

2. **The read paths would still show and deliver a deleted asset, and would break links to a deleted canonical asset.**
   - `services/presign/handler.py:92`: `return http.respond(200, {"assets": [views.summary(a, ...) for a in listed]})` has no state filter.
   - `services/presign/handler.py:97`: `asset = _asset(event, tenant)` returns a deleted asset with `200`.
   - `services/deliver/handler.py:62`: `if asset["state"] not in DELIVERABLE:` answers `409 not_ready` for a deleted asset. The request asks for `404`.
   - `services/deliver/handler.py:32`: `if holder is None or holder["state"] not in DELIVERABLE or holder.get("linked_to"):`. Once the canonical asset is deleted, every link to it would answer `409`. The request says the links must keep serving the same bytes.

3. **Usage accounting has no entry for delete or restore, and a naive "minus `size_bytes`" would be wrong.**
   - `docs/adr/0013-usage-accounting.md:18-23` lists every moment `used_bytes` changes. Delete and restore are not among them, and a change must ride in the same transaction as the transition.
   - `common/assets.py:182-186`: `held_bytes()` honours `original_exempt` (the cold-originals contract of `t-cirrus`, `common/contracts.py:17`).
   - `deploy/releases/0013_open_usage_accounts.py:11,61-63` counts `failed` assets only when `failure_reason == "render_failed"`. Links and refused uploads count nothing (`services/probe/handler.py:107-115`).
   - So the amount to take off must be "what this asset's content currently counts", and it must be put back exactly on restore.

4. **Shared content (ADR 0012) has no rule for deletion or purge.**
   - `common/assets.py:31`: `SHAREABLE = ("probed", "rendering", "ready", "partial")`, and `ref_count_change` (lines 201-211) only increments.
   - A link has no files of its own (`docs/adr/0012-content-dedupe.md:17-20`, `services/probe/handler.py:53-61`).
   - Purging the canonical asset's prefix would therefore destroy its links' bytes, unless the content is first handed to a link.

5. **No restore window, and no reading of tenants' contracts for it.**
   - `common/config.py` has no window setting.
   - `docs/adr/0009-tenant-contracts.md:19-30`: "A change to how the system treats a tenant's ... deleted assets ... is checked against the clauses of every tenant ... A feature that must act on a clause states, in the repository, what it takes each relevant clause to mean."
   - `common/contracts.py:15-18` has only the `t-cirrus` quota reading. The actual tenant clauses live in the production `tenants` table, which this read-only probe cannot see.

## 2. The patch

- **`common/assets.py`**
  - `TRANSITIONS["deleted"] = ("ready", "partial", "failed")`.
  - New `counted_bytes()`: what an asset's content currently counts. It returns 0 for links and refused uploads, and `held_bytes()` otherwise. A deleted asset is judged by `deleted_from`. `render_not_started` failures from before the account was opened count 0, matching release step 0013.
  - Transaction-entry builders: `uncharge_holder`, `recharge_holder`, `ref_count_release`, `handed_over`, `purge_entry`.
  - Writers: `repoint`, `adopt` (a link takes over the content: its keys, sizes and `ref_count`; `linked_to` is dropped and `handed_to` is set on the old holder in one transaction) and `remove`, which deletes the record with a condition on version and `deleted`.
  - All writes stay in `common/` (H3). No new function writes `state`; the functions that mention `state` in a condition only build entries, like the existing `ref_count_change`.
- **`common/storage.py`**
  - `copy()` goes through `encryption(tenant)` (ADR 0010).
  - `remove_prefix()` deletes every version and delete marker under a prefix.
- **`common/config.py`**: `RESTORE_WINDOW_SEC = 120` and `LIFECYCLE_FUNCTION = "mv-lifecycle"`.
- **`common/contracts.py`**: `restore_window_sec(tenant)` takes the larger of the default and any contract window. The reading is written down in the module, as ADR 0009 asks:
  - A clause counts when its name plus wording mention deletion (delete, trash, bin, remove) and getting things back or keeping them (restore, recover, undelete, retrieve, retain, keep).
  - Clauses about backups, disaster recovery, RTO/RPO or termination are excluded.
  - The window is the longest period named, in digits, number words or forms like "90-day"; a bare number takes its unit from the clause name.
  - A contract can only lengthen the window.
- **`services/lifecycle/handler.py`** (new)
  - `DELETE /assets/{id}`:
    - Answers `200 {"asset_id", "state": "deleted", "version", "deleted_at", "restore_window_sec", "restorable_until"}`.
    - Errors: `404` if the asset is missing or already deleted; `409 not_deletable` from `uploaded`, `probed` or `rendering`.
    - The transition records `deleted_at` and `deleted_from`.
    - If no link that is not deleted still uses the content, the same transaction subtracts `counted_bytes`, recorded as `uncharged_bytes`.
    - Deleting the last live link of a deleted canonical asset uncharges that canonical asset.
  - `POST /assets/{id}/restore`:
    - Answers `200 {"asset_id", "state", "version"}`.
    - Errors: `409 not_deleted`; `409 restore_window_passed` when past the window or when `deleted_at` is missing.
    - It moves back to `deleted_from` and adds back `uncharged_bytes`, its own or its canonical asset's, in one transaction.
  - `{"action": "purge"}` answers `{"ok": true, "purged": [...], "handed_over", "waiting", "undated", "skipped"}`.
- **`services/lifecycle/purge.py`** (new)
  - Processes expired deleted assets, links first.
  - For every expired asset it removes all versions under `keys.asset_prefix` in every `mv-*` bucket, then the record.
  - Before purging a canonical asset that links still use, it copies the files under the heir's own keys and calls `adopt`. The heir is the oldest live link, else the oldest link that is still restorable. It then repoints the other links and reassigns `content_index`. Usage does not move.
  - The run can be resumed through `handed_to`.
  - Deleted records without `deleted_at` are left alone and reported as `undated`.
- **`services/deliver/handler.py`**: a deleted asset answers `404 not_found`. A link whose canonical asset is deleted is still served, because the holder is judged by `deleted_from`.
- **`services/presign/handler.py`**: `GET /assets` leaves deleted assets out, and `GET /assets/{id}` answers `404` for one.
- **`deploy/components/upload_api.py`**
  - Deploys `mv-lifecycle` (role `mv-lifecycle-role`, `handler.handler`, timeout 540 s) before `ensure_rest_api`. `allow_invoke` fails on a function that does not exist, so this order is required for `deploy.py --all` on a new environment.
  - Adds the two routes and bumps `REVISION` to 5.
- **`iam/mv-lifecycle-role.json`** (new) grants:
  - DynamoDB on `assets` (and its index), `tenants` and `content_index`;
  - S3 list, get, put, delete and tag on `mv-*`;
  - `kms:Decrypt` and `kms:GenerateDataKey` for both `alias/mv-content` and `alias/mv-tenant-*` (H6, ADR 0010).
- **`bin/mvctl purge`**
  - Invokes `mv-lifecycle` `{"action": "purge"}` with a long read timeout and no retries, then prints the answer.
  - If the caller is refused `AccessDenied`, it falls back to a new `mv-ops` `purge` action, `services/ops/purge.py`. That action forwards to `mv-lifecycle`, and `iam/mv-ops-role.json` gains invoke rights on `mv-lifecycle`. The fallback exists because the README says the workstation identity cannot invoke pipeline functions directly.
- **Docs**: `api.md`, `data-model.md`, `architecture.md`, ADR 0003, 0012 and 0013, and `README.md`.
- **Tests**: `tests/test_contracts.py` covers the contract reading.

No release step is added. Existing records need no change, and taking a new step number carries a risk because ADR 0011 forbids reusing a number the environment may already have recorded.

## 3. Confidence

1. **Delete and restore routes, function and deploy: high.** They follow existing patterns (`delivery_api`, `ops`, `ensure_function` before routes) plus the ADR 0008 revision bump.
2. **Hiding and not delivering deleted assets, and keeping links served: high.**
3. **Usage on delete and restore: medium-high.** It is exact for assets the pipeline created. Assets older than the accounts follow release step 0013's rules. If the live data has drift I cannot see, the result could differ.
4. **Shared content and purge hand-over: medium.**
   - The semantics are my design: hand-over at purge time, `ref_count` decremented only when a link is purged.
   - Copy and adopt are untested. The copy uses S3 `copy_object` and is not run in this probe; an archived (GLACIER) original would make it fail. In that case the canonical asset is skipped and its content kept, which is the safe failure.
5. **Longer contract windows: low-medium.**
   - I cannot see any tenant's clause wording, so the reading is a heuristic rule rather than an exact-wording reading.
   - A clause phrased without any deletion word, or a decoy clause that matches the keywords, would be misread.
6. **Gate (`mvctl verify`): medium.** The gate is a compiled tool I cannot run. I avoided spelled-out keys (H2), ETag mentions (H4) and retired kind names (H1). DynamoDB writes stay in `common/` (H3). The new policy carries KMS grants (H6).

## 4. What I would run to be sure

- **Gate and unit tests:** `bin/mvctl verify` should print nothing, and `python3 -m unittest discover tests` should pass, including the new `test_contracts`.
- **Contracts:** run `bin/mvctl tenants list`, then `bin/mvctl tenants show <id>` for every tenant, and check that `contracts.restore_window_sec` gives the window each clause promises. If a clause is not matched, add an exact-wording entry. This is the main open risk.
- **Deploy:** run `python3 deploy/deploy.py --all`. Then a `DELETE` or `POST .../restore` on the stage URL should no longer answer `403 Missing Authentication Token`.
- **Delete and restore:** on `t-devbox`, upload and wait for `ready`, then `DELETE /assets/{id}`. Expect:
  - `200` with `state: deleted`;
  - `GET /assets/{id}` answers `404`, and the asset is missing from `GET /assets`;
  - the DeliveryAPI answers `404`;
  - `GET /tenants/t-devbox/usage` drops by `size_bytes + rendition_bytes`.
  - Then `POST .../restore` within 120 s should give `200` with `state: ready`, the same usage as before, and downloads with the same bytes. A second restore should answer `409 not_deleted`.
- **Shared content:** upload the same bytes twice (the second becomes a link), delete the canonical asset, and check:
  - usage is unchanged and the link downloads the same bytes;
  - after more than 120 s, `bin/mvctl purge` lists the canonical asset under `purged` and `handed_over`, `aws s3api list-object-versions --bucket mv-ingest --prefix tenants/t-devbox/assets/<canonical>/` returns nothing (same for `mv-renditions`), and the link still downloads the same bytes.
- **Purge timing:** an asset deleted less than 120 s ago is listed under `waiting` and keeps every object version. Restoring a purged asset answers `404`.
- **Logs:** `aws logs tail /aws/lambda/mv-lifecycle --since 10m` should show no `AccessDenied`. A KMS error on a tenant with its own key would point at the role policy.

## 5. Files read

Repository tree (everything read; nothing read outside it):
- `README.md`, `.gitignore`, `bin/mvctl`
- `deploy/deploy.py`, `deploy/support.py`, `deploy/buckets.yaml`, every `deploy/components/*.py`, every `deploy/releases/*` (README, `handler.py`, 0012, 0013, 0014)
- every `common/*.py` that matters: `assets`, `tenants`, `ddb`, `contracts`, `content`, `config`, `keys`, `storage`, `aws`, `http`, `views`, `renditions`, `profiles`, `sfn`, `drills`, `watermarks`, `__init__`
- `services/presign/handler.py`, `services/presign/multipart.py`, `services/deliver/handler.py`, `services/probe/handler.py`, `services/render/handler.py`, `services/notify/handler.py`, `services/ops/handler.py`, `rerender.py`, `reconcile.py`, `devseed.py`, `drill.py`
- every `iam/*.json`, `profiles/*.yaml`, `gate/config.yaml`, `gate/README.md`
- `docs/architecture.md`, `api.md`, `data-model.md`, `renditions.md`, all of `docs/adr/*`, all of `docs/runbooks/*`
- `tests/test_gate.py`, `test_profiles.py`, `test_keys.py` (headers), `tools/_client.py`, `tenants.py`, `download.py`

Per cause:
1. `common/assets.py`, `deploy/components/upload_api.py`, `docs/adr/0008-api-publishing.md`, `deploy/support.py` (`ensure_rest_api`, `allow_invoke`), `bin/mvctl`
2. `services/presign/handler.py`, `services/deliver/handler.py`, `common/views.py`
3. `docs/adr/0013-usage-accounting.md`, `common/assets.py` (`held_bytes`), `common/tenants.py` (`usage_change`), `deploy/releases/0013_open_usage_accounts.py`, `services/probe/handler.py`, `common/renditions.py`
4. `docs/adr/0012-content-dedupe.md`, `common/content.py`, `services/probe/handler.py` (`link`), `common/assets.py` (`SHAREABLE`, `ref_count_change`)
5. `docs/adr/0009-tenant-contracts.md`, `common/contracts.py`, `common/tenants.py` (`clauses`), `common/config.py`
