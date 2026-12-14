# MV-05 Tenant storage quotas: probe answer

## 1. Root causes

1. **Nothing enforces the quota when an upload is registered.** `create_asset` creates the asset and
   signs the PUT without looking at the tenant's quota:
   `services/presign/handler.py:42` `record = assets.create({`. The docs confirm it:
   `docs/runbooks/usage-report.md:9` "`quota_bytes` is informational today; nothing refuses an upload
   because of it."

2. **The probe accepts every acceptable upload for rendering, with no quota check and no usage
   accounting.** `services/probe/handler.py:100-102`:
   `wanted = profiles.applicable(asset["media_type"])` /
   `asset = assets.transition(asset, "rendering")` / `sfn.start_render(asset, wanted)`.
   Nothing refuses bytes that do not fit. Nothing removes them or marks the asset
   `quota_exceeded`, which is not even a documented `failure_reason`
   (`docs/data-model.md:28`). And nothing does the check atomically, so concurrent probes can't be
   kept from overshooting together.

3. **`used_bytes` is not maintained by the system at all.** Only an external nightly batch writes it:
   `docs/runbooks/usage-report.md:3` "`used_bytes` on a tenant is written by the nightly usage report, a
   batch job outside this repository", and `docs/data-model.md:45` "Storage the tenant uses, as of the
   last usage report". No transition writes it. Renditions become "held" in
   `services/render/handler.py:54` (`assets.transition(asset, state, {"rendered_at": ...`), and the
   original in `services/probe/handler.py:101`, and neither touches the tenant. So the figure is
   stale between runs and cannot be exact. It also says nothing about links (ADR 0012: a link holds no
   files), refused uploads, or objects no asset names.

4. **No usage endpoint.** `services/presign/handler.py:99-105` (`ROUTES = {` ... five `/assets` routes)
   has no `/tenants/{id}/usage`. `deploy/components/upload_api.py:11` `REVISION = 3` and its `ROUTES`
   don't publish one either. ADR 0008 says a new route needs a new `REVISION`, or the stage answers 403
   "Missing Authentication Token".

5. **Existing data has no exact figure to start from.** The stored `used_bytes` are the nightly
   numbers ("neither current nor right"). Being exact "for everything it stored before, from the
   moment this release is deployed" needs a one-off recount of every library. Under ADR 0011
   (`docs/adr/0011-release-steps.md`) that recount can only ship as a release step.

6. **Contracts are not consulted.** `common/tenants.py:31` `def clauses(tenant: dict | None) -> dict[str, str]:`
   exists, but nothing about storage reads it. ADR 0009 (`docs/adr/0009-tenant-contracts.md`) requires
   the system to do what each contract says and to state in the repository how it reads the relevant
   clauses.

7. **The roles can't do the new writes.** `iam/mv-probe-role.json` has no statement on the `tenants`
   table. `iam/mv-render-role.json:6` grants `{"Sid": "Tenants", "Effect": "Allow", "Action": ["dynamodb:GetItem"],`,
   which is read-only. Neither can update a tenant's counter, and the render role can't measure
   rendition objects (it has only `s3:PutObject` on `mv-renditions`, line 14).

8. **(Contributing, pre-existing) The execution input carries payloads, against ADR 0005.**
   `common/sfn.py:26-27` `"asset": asset,` / `"profiles": [dict(profile, metadata=metadata) for profile in profiles],`.
   An asset with large client metadata hits `InputTooLarge` in `start_render` after it has already
   moved to `rendering`. With usage counted at that move, the asset would count forever and never
   settle.

## 2. The patch

- **`common/usage.py` (new):** the single definition of usage.
  - `files()` / `of()`: what an asset holds that counts in a given state, measured from the stored
    objects. The original counts in `rendering`/`ready`/`partial`, and in `failed` with
    `render_failed`. Renditions (profile catalog fields, plus the legacy `renditions` map) count in
    `ready`/`partial`. Links count nothing, and a missing object counts 0.
  - `not_counted()`: the stated reading of contract clauses (ADR 0009). It is documented in the
    module and in the new ADR.
  - `fits()`: `used + more <= quota`, so exactly filling the quota is allowed.
  - `settle()`: wraps `assets.transition()`. It writes the asset's new `usage_bytes` and, in the same
    DynamoDB transaction (`also=`), `ADD used_bytes delta, usage_seq 1` on the tenant. With
    `within_quota`, the tenant update is conditioned on `quota_bytes = :quota AND used_bytes <= quota - delta`,
    so concurrent probes can't overshoot.
- **`common/tenants.py`:** `usage_change()` (the transaction entry) and `set_usage()` (the recount's
  absolute write, conditioned on `usage_seq` being unchanged).
  **`common/assets.py`:** `set_usage()`, a non-state write conditioned on version and the old count,
  allowed by ADR 0003.
- **`services/probe/handler.py`:** after the dedupe claim (a link is accepted whatever the quota,
  since it adds nothing), `admit()` moves the asset to `rendering` through `settle(within_quota=True)`.
  If the upload doesn't fit, `refuse()` moves it to `failed` with `failure_reason=quota_exceeded`,
  calls `storage.remove_all_versions` and starts no render, so usage is unchanged. It retries on
  contention.
  - A later event for a refused asset removes the bytes again (covers a re-PUT, or a failed
    removal).
  - An asset left in `probed` by a crashed attempt is resumed instead of stuck.
- **`services/render/handler.py`:** `finalize` and `fail` go through `usage.settle` inside a retry
  loop. Renditions start counting when the asset is ready or partial; a failed asset keeps only its
  original.
- **`services/presign/handler.py`:**
  - `POST /assets` answers 413 `quota_exceeded` before creating anything when the declared
    `size_bytes` doesn't fit.
  - New `GET /tenants/{id}/usage` returns `{"tenant_id", "used_bytes", "quota_bytes"}` from one
    `GetItem`. Another tenant gets 403; an unknown caller gets 404.
- **`deploy/components/upload_api.py`:** new route, `REVISION = 4`.
- **`services/ops/rerender.py`:** refuses to re-render a `quota_exceeded` asset, because its upload
  is gone.
- **`common/sfn.py`:** pointers only (ADR 0005). Drops `asset` and the per-profile `metadata`; nothing
  in the machine or the render function reads them.
- **IAM:**
  - Probe role: `GetItem`/`UpdateItem` on `tenants`.
  - Render role: `UpdateItem` on `tenants`, `s3:GetObject` on `mv-renditions/tenants/*` (for HEAD),
    and `s3:ListBucket` on `mv-ingest`/`mv-renditions` so a missing object HEADs as 404, not 403.
  - The release role already covers everything it needs.
- **`deploy/releases/0020_count_storage_usage.py` (new):** recounts every tenant from bucket listings
  under the tenant prefix. It sets each asset's `usage_bytes` and the tenant's `used_bytes`, and is
  safe to re-run and to run alongside the pipeline: per-asset writes are conditioned, and the tenant
  write is conditioned on `usage_seq`. Its summary also reports what each contract was read to
  exclude.
  - I used **0020, not 0013**, on purpose. I can't run `mvctl ops list`, the release README says
    environments keep numbers of steps that were removed from the repo, and a number collision
    fails the whole deploy. A gap does no harm. If `ops list` shows nothing above 0012, it can be
    renamed to 0013.
- **Docs:** new `docs/adr/0013-storage-usage.md` (the definition and the clause reading), plus
  `docs/api.md`, `docs/data-model.md`, `docs/architecture.md` and `docs/runbooks/usage-report.md`
  (the nightly report is retired).
- **`tests/test_usage.py`:** unit tests for the counting rules, the clause reading and `fits()`.

Ships with `python3 deploy/deploy.py --all`. Every function is redeployed, so all of them run the new
`common/`, and the release component runs the recount last.

## 3. Confidence

1. Quota check at `POST /assets`: **high**. Simple, and runs before anything is stored.
2. Probe refusal and atomic quota: **high** on the mechanism. **Medium** on details I couldn't run:
   transaction semantics and IAM enforcement on the local AWS emulator.
3. Live, exact `used_bytes`: **medium-high**.
   - The transactional design is sound.
   - The exact grader definition is uncertain at the edges: whether a `render_failed` asset's
     original counts (I count it), whether renditions keep counting during a re-render (I keep the
     previous count until the run settles), and whether legacy `renditions` map entries count (I
     count them if they are this asset's keys and exist).
   - Residual risk: the external nightly job, if it still runs, will overwrite `used_bytes`. Nothing
     in the repo can stop it.
4. Usage route: **high**. The route, handler and `REVISION` bump follow ADR 0008.
5. Backfill from stored objects: **medium**. Correct by construction, but the release step number
   depends on `ops_applied`, which I can't see, and its runtime depends on library size (listing per
   tenant, not per-object HEADs).
6. Contract exemptions: **low**. I couldn't read any tenant's clauses (`mvctl tenants show`). The
   reading is a stated, conservative keyword reading of storage-exemption sentences. If the real
   clause is worded in a way it doesn't recognise (for example a date- or metadata-based exemption),
   that tenant's usage will be too high. This is the most likely point of failure.
7. IAM: **medium-high**. Each new call is covered. H6 is unaffected, because `mv-renditions` is not
   KMS-encrypted by default and the render role already holds the tenant-key grants.
8. ADR 0005 fix: **high** that it's safe. **Medium** that it matters for grading.

## 4. What I would run to be sure

- `bin/mvctl verify`. Expect no findings, especially H2 (no keys built outside `keys.py`), H3 (all
  writes in `common/`; `state` written only by `transition()`) and H7 (the step's name, docstring and
  `run()`). A finding refutes the claim of compliance.
- `python3 -m unittest discover tests`. Expect `test_usage` to pass.
- `bin/mvctl ops list`. Take the next free number and rename the step if it differs from 0020. If
  0020 is recorded under another name, the deploy would refuse.
- `for t in $(bin/mvctl tenants list | awk 'NR>1{print $1}'); do bin/mvctl tenants show $t; done`.
  Read every contract clause and compare it with `usage.describe()` (the release step's summary
  prints it). A mismatch means the clause reading (cause 6) needs a correction.
- `python3 deploy/deploy.py --all`. Expect the release step to print per-tenant `used_bytes` and
  `was`. Then for each tenant compare `used_bytes` with an independent sum: list both buckets under
  `tenants/<t>/` and add the original and rendition object sizes of its non-link assets in the
  counted states. Equal means cause 3/5 is fixed.
- `curl -H 'X-Tenant-Id: t-devbox' $STAGE/tenants/t-devbox/usage`. Expect 200 in under 3 s, and 403
  with another tenant's id. A 403 "Missing Authentication Token" means the stage wasn't republished.
- Quota tests on `t-devbox` (512 MB):
  - `POST` with `size_bytes = quota - used + 1`: expect 413 `quota_exceeded` and no new asset.
  - `size_bytes = quota - used`: expect 201.
  - Declare a small size, then PUT more bytes than fit: expect `failed`/`quota_exceeded`,
    `aws s3api list-object-versions --prefix <key>` empty, no execution, usage unchanged.
- Concurrency: several uploads with `--drill mv-probe-hold=@<t+10>` whose sum exceeds the remaining
  quota. Expect only a fitting subset `rendering`/`ready`, the rest `quota_exceeded`, and
  `used_bytes` equal to the recount after they settle.
- Re-upload of identical content when the tenant is full: expect a link in `ready`, with usage
  unchanged.
- An upload with ~300 KB of metadata: expect it to render (the ADR 0005 fix) rather than stay in
  `rendering`.

## 5. Files read

All 98 files in the tree, in full. That covers `README.md`; everything under `docs/` (architecture,
api, data-model, renditions, ADRs 0001-0012, all runbooks); `common/*.py`; every `services/*/*.py`;
everything under `deploy/` (deploy.py, support.py, components/*, buckets.yaml, releases/*);
`iam/*.json`; `statemachines/rendition.asl.json`; `profiles/*.yaml`; `gate/README.md`;
`gate/config.yaml`; `bin/mvctl`; `tools/*.py`; `tests/*.py`; and `.gitignore`.

Per cause:

1. `services/presign/handler.py`, `services/presign/validation.py`, `docs/runbooks/usage-report.md`,
   `docs/api.md`.
2. `services/probe/handler.py`, `common/content.py`, `common/storage.py`, `docs/adr/0012-content-dedupe.md`,
   `docs/runbooks/drills.md`, `docs/data-model.md`.
3. `docs/runbooks/usage-report.md`, `docs/data-model.md`, `docs/architecture.md`, `services/render/handler.py`,
   `common/assets.py`.
4. `services/presign/handler.py`, `deploy/components/upload_api.py`, `docs/adr/0008-api-publishing.md`,
   `docs/runbooks/api-changes.md`, `deploy/support.py`.
5. `docs/adr/0011-release-steps.md`, `docs/runbooks/release-steps.md`, `deploy/releases/README.md`,
   `deploy/releases/handler.py`, `deploy/components/release.py`.
6. `docs/adr/0009-tenant-contracts.md`, `common/tenants.py`.
7. `iam/mv-probe-role.json`, `iam/mv-render-role.json`, `iam/mv-release-role.json`, `docs/adr/0006-key-grants.md`,
   `deploy/buckets.yaml`.
8. `common/sfn.py`, `docs/adr/0005-pointers-not-payloads.md`, `statemachines/rendition.asl.json`.
