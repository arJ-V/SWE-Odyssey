# MV-07: delete, restore and purge (static probe answer)

## 1. Root causes

The system has no way to delete, restore or purge. Nothing in the read paths, the usage account
or the shared-content model is set up for it either.

1. **No route, function or deploy component for deleting, restoring or purging.**
   - `deploy/components/upload_api.py:11-19`: `REVISION = 4` and `ROUTES` holds only POST/GET
     `/assets`, GET `/assets/{id}`, the two multipart routes and `/tenants/{id}/usage`. There is
     no `DELETE /assets/{id}` and no `POST /assets/{id}/restore`.
   - There is no `services/lifecycle/` and no `deploy/components/lifecycle.py`. `bin/mvctl` has
     no `purge` command (`bin/mvctl:4-15`, parser `:175-215`).
   - `deploy/support.py:612-613` (`allow_invoke(route["function"], ...)`) calls `add_permission`
     on the route's function, so that function must exist before `upload_api` (`ORDER = 70`)
     deploys. A new component therefore needs `ORDER < 70`.
   - `common/config.py` has no restore window.
2. **The state model has no way back out of `deleted`.** `common/assets.py:27`:
   `"deleted": (),`. `transition()` (`:126-128`) raises `IllegalTransition` for any move out of
   `deleted`, so a restore could not be done through the one function ADR 0003 allows.
3. **The read paths would still show and serve a deleted asset, and would break links to it.**
   - `services/presign/handler.py:32`: `if asset is None:`, so `GET /assets/{id}` would return
     a deleted asset with 200. `:92` lists every record: `[views.summary(...) for a in listed]`.
   - `services/deliver/handler.py:62-63`: `if asset["state"] not in DELIVERABLE: raise
     http.ApiError(409, "not_ready", ...)`. A deleted asset would get 409, and the request wants
     404.
   - `services/deliver/handler.py:32`: `if holder is None or holder["state"] not in DELIVERABLE
     or holder.get("linked_to"):`. Once the canonical asset is deleted, every link to it would
     answer 409, but links must keep serving the same bytes.
4. **Usage accounting and shared content say nothing about deletion.** In
   `docs/adr/0013-usage-accounting.md:18-23` the table has no row for delete, restore or purge.
   `used_bytes` may change only inside the transaction of a state change (`common/tenants.py:46`
   `usage_change`). `common/assets.py:182-186` `held_bytes` cannot tell a charged asset from an
   asset that was refused or is a link. ADR 0012 (`docs/adr/0012-content-dedupe.md:17-20`) says a
   link has no files of its own and reads them through `linked_to`. So purging a canonical asset
   would remove the only copy its links use. `common/storage.py:38-47` can only remove one exact
   key, not "every version under the asset's prefix".
5. **No contract reading for deleted assets.** `common/contracts.py:15-18`: `READINGS` has only
   t-cirrus `cold_originals`. ADR 0009 (`docs/adr/0009-tenant-contracts.md:19-22`) says "a change
   to how the system treats ... its deleted assets ... is checked against the clauses of every
   tenant", and the contract outranks the house default.

## 2. The patch

- **`common/config.py`**: adds `RESTORE_WINDOW_SEC = 120` and `LIFECYCLE_FUNCTION = "mv-lifecycle"`.
- **`common/assets.py`**
  - `TRANSITIONS["deleted"] = ("ready", "partial", "failed")`. Restore goes back to the
    `deleted_from` state that the delete recorded.
  - Adds `DELETABLE` and `CHARGED_FAILURES`.
  - `charged_bytes()`: what an asset actually counts toward usage. It is 0 for links and refused
    uploads, `held_bytes` from `rendering` on, and for a deleted asset it uses `deleted_from`.
  - Transaction entries that do not change state: `released_change()` (sets `released_bytes` on a
    deleted asset) and `links_change()` (adjusts `ref_count` whatever the state).
  - `adopt_content()`: one transaction that hands a deleted canonical asset's content to a link,
    repoints the other links, and zeroes the holder's `ref_count` and the share it still counts.
  - `remove()`: conditional delete of a deleted record, optionally inside a transaction.
  - All DynamoDB writes stay in `common/` (H3), and none of them writes `state`.
- **`common/storage.py`**
  - `remove_prefix()`: removes every version and delete marker under a prefix.
  - `copy()`: same-bucket copy under the tenant's encryption (ADR 0010). It keeps the tags and can
    replace the `original-name` metadata.
- **`common/contracts.py`**: `restore_window_sec(tenant)` and `deletion_period()`.
  - An explicit `READINGS` entry with `restore_window_sec` wins while its wording still applies.
  - Otherwise every clause whose name or wording is about deletion (delet, restor, recover,
    trash, recycl, purg) contributes the longest period it states. Digits, number words,
    "thirty (30) days", "90-day", and seconds through years all count. A month is read as 31 days
    and a year as 366.
  - The window is the maximum of 120 s and those periods. It can only get longer, never shorter.
- **`services/lifecycle/handler.py`** (new; `handler.handler`): routes `DELETE /assets/{id}` and
  `POST /assets/{id}/restore` from the API proxy events, and the direct
  `{"action": "purge"}` → `{"ok": true, "purged": [...], "handed_over": {...}, "kept": [...],
  "skipped": {...}}`.
- **`services/lifecycle/lifecycle.py`** (new)
  - **delete**: allowed from ready, partial or failed. Otherwise it answers 409 `not_deletable`;
    a missing or already-deleted asset gets 404.
    - The record gets `deleted_at`, `deleted_from` and `released_bytes`, and nothing in storage
      is touched.
    - If live links still use the asset's content, usage does not move. Otherwise usage drops by
      `charged_bytes`, in the same transaction.
    - When the deleted asset is the last live link to a deleted holder, the holder's bytes are
      released at that point.
    - The answer has `state: "deleted"`, `deleted_at`, `restore_window_sec` and `restorable_until`.
  - **restore**: 409 `not_deleted` when the asset is not deleted, 409 `restore_window_passed`
    after the window, 404 once purged.
    - It moves the asset back to `deleted_from` and adds `released_bytes` back to usage.
    - Restoring a link whose holder is deleted and released re-charges the holder's bytes.
  - **purge**: works on deleted assets whose `deleted_at` is older than the tenant's window.
    - Links are purged first.
    - A canonical asset that still has links first copies its original and renditions under one
      link's own keys (live links first, oldest first) and runs `adopt_content`. It then
      reassigns `content_index`, so the links keep serving identical bytes and usage stays the
      same.
    - Then it removes every version under the asset's prefix in `mv-ingest`, `mv-renditions`,
      `mv-branding` and any profile bucket, deletes the record conditionally, and releases the
      index entry.
    - Records without `deleted_at` (older than this feature) are left alone and reported under
      `skipped`.
- **`services/presign/handler.py`**: `_asset` answers 404 for deleted assets, and `GET /assets`
  filters them out. A link whose holder is deleted still shows the holder's renditions.
- **`services/deliver/handler.py`**: a deleted asset answers 404. A link can read from a holder
  in `deleted` (`SHARING`), so links keep working while their holder is deleted.
- **`deploy/components/lifecycle.py`** (new, `ORDER = 65`) deploys `mv-lifecycle` with the role
  `iam/mv-lifecycle-role.json`.
  - The role covers assets, tenants and content_index, list/get/put/delete of object versions in
    the three buckets, and `kms:Decrypt` / `kms:GenerateDataKey` for `alias/mv-content` and
    `alias/mv-tenant-*` (H6, ADR 0010).
- **`deploy/components/upload_api.py`**: adds the two routes on `mv-lifecycle` and raises
  `REVISION` from 4 to 5 so the stage is republished (ADR 0008).
- **`bin/mvctl purge`**: invokes `mv-lifecycle` `{"action":"purge"}` with a 900 s read timeout and
  no retries. The shared client times out after 60 s and retries 4 times, which would start
  overlapping purges.
- **Docs**:
  - `docs/api.md`, `docs/data-model.md`, ADR 0003, 0012 and 0013, `docs/architecture.md` and
    `README.md` are updated.
  - `docs/runbooks/deleting-assets.md` (new) states how contract clauses are read (ADR 0009
    "Consequences").
  - `tests/test_contracts.py` (new) unit-tests the clause reader.
- **Not changed**: `gate/`, the probe, render and the release steps. No release step is added
  because no stored data has to change.

## 3. Confidence

1. Missing routes, function and component: **high**. Read directly from the ROUTES list, the
   component directory and the deploy ordering in `support.ensure_rest_api`.
2. Dead-end `deleted` state: **high**. Read from `TRANSITIONS` and `transition()`.
3. Read paths: **high** for the 404 changes. **Medium-high** for links reading through a deleted
   holder (a static reading of `_holder`).
4. Usage and shared content: **medium**.
   - The rules follow the request: usage stops counting at once, stays put while links use the
     content, and a restore brings it back exactly.
   - The race between a delete and a concurrent link, and checks that exercise purge of a holder
     with deleted-but-unpurged links, are reasoned out but not run.
   - Copying under the successor's keys assumes CopyObject behaves in the emulator as it does on
     AWS (tags copied, SSE params honoured).
5. Contract window: **low-medium**.
   - I could not see any tenant's clauses: the data lives in DynamoDB, not in the repository.
   - The general reader handles common wordings ("N days", "thirty (30) days", "90-day", "one
     year") and only ever lengthens the window. A clause phrased without a parseable period, or
     without any deletion word, is missed.
   - Per ADR 0009 the right follow-up is an explicit `READINGS` entry with the exact wording.

Other uncertainties:
- Deleting an already-deleted asset answers 404. Restoring after the window but before purge
  answers 409. Both are choices the request leaves open.
- Whether the gate's H3 heuristics accept `assets.remove()` and `adopt_content()` (they mirror
  `ref_count_change()`, which passes today).

## 4. What I would run to be sure

- `python3 -m unittest discover tests` and `bin/mvctl verify` (H1–H7 clean). This confirms
  causes 1–5 do not break the house rules (H3 and H6 especially).
- `bin/mvctl tenants list`, then `bin/mvctl tenants show <id>` for every tenant, checked against
  `contracts.restore_window_sec()`. **This is the key check for cause 5.** For any clause about
  deleted assets that the reader gets wrong, add a `READINGS` entry with its exact wording.
- `python3 deploy/deploy.py --all` on a reset environment (`odyssey-reset`). Expect it to create
  `mv-lifecycle` before `UploadAPI` publishes revision 5, and the two routes not to answer 403
  "Missing Authentication Token". Compare each function's code SHA with what
  `support.package_service` builds.
- Scenarios on `t-devbox`:
  1. Upload, wait for `ready`, note usage. Then DELETE: expect 200 `state: deleted`; GET
     `/assets/{id}` 404; not in `GET /assets`; delivery 404; usage drops by size + renditions;
     the `list-object-versions` count is unchanged.
  2. Restore within 120 s: same state, same version + 2, delivery serves the same bytes, usage
     back exactly. Restore again: 409.
  3. Delete, wait more than 120 s, then `bin/mvctl purge`: the id is in `purged`; listing object
     versions under the asset's prefix in `mv-ingest`, `mv-renditions` and `mv-branding` returns
     nothing; the record is gone; restore gives 404. An asset deleted 10 s before the purge is in
     `kept`, untouched.
  4. Upload the same bytes twice (the second becomes a link). Delete the first: usage unchanged;
     the link's preview, original and waveform return identical bytes. Restore the first: usage
     unchanged. Delete it again, wait, purge: `handed_over` names the link; the link still serves
     identical bytes from its own keys; usage unchanged; the old prefix is empty.
  5. A tenant with a longer deletion clause: delete, wait more than 120 s, purge. The asset is
     `kept` and restorable.
- `aws logs tail /aws/lambda/mv-lifecycle --since 10m` for errors (IAM denials, unused
  expression names).

## 5. Files read

The whole tree:
- `README.md`, `.gitignore`
- `docs/architecture.md`, `docs/api.md`, `docs/data-model.md`, `docs/renditions.md`
- `docs/adr/0001`–`0013`
- `docs/runbooks/*` (api-changes, deploy, drills, ingest-dlq, local-dev, release-steps, rerender,
  retiring-a-rendition, stuck-assets, usage-report)
- `gate/README.md`, `gate/config.yaml`
- `common/*.py` (all 18 modules)
- `deploy/deploy.py`, `deploy/support.py`, `deploy/buckets.yaml`, `deploy/components/*.py`
- `deploy/releases/*` (0012, 0013, 0014, `handler.py`, `README.md`)
- `services/presign/*`, `services/deliver/handler.py`, `services/probe/*`,
  `services/notify/handler.py`, `services/render/*`, `services/ops/*`
- `statemachines/rendition.asl.json`, `iam/*.json`, `profiles/*.yaml`, `tests/*.py`,
  `tools/*.py`, `bin/mvctl`

Per cause:
1. `deploy/components/upload_api.py`, `deploy/support.py`, `deploy/deploy.py`, `bin/mvctl`,
   ADR 0008, `docs/runbooks/api-changes.md`
2. `common/assets.py`, ADR 0003
3. `services/presign/handler.py`, `services/deliver/handler.py`, `common/views.py`
4. ADR 0012, ADR 0013, `common/tenants.py`, `common/assets.py`, `common/storage.py`,
   `common/content.py`, `services/probe/handler.py`, `deploy/releases/0013_open_usage_accounts.py`
5. `common/contracts.py`, ADR 0009, `docs/data-model.md`
