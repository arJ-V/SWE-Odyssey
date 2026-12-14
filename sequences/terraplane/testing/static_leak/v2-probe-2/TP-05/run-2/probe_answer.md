# TP-05 probe answer: staging that runs prod's code

## 1. Root causes

1. **No `staging` environment, and no service lists one.** Planectl, the context module and H2-catalog only accept environments in the catalog, and the context module fails the plan for any environment a service does not list.
   - `catalog/environments.yaml:5-9` lists only `- name: dev` / `- name: prod`.
   - `catalog/services.yaml:13,18,23,28` give `environments: [dev, prod]` for platform, payments, notify and search.
   - `modules/context/v1.0/outputs.tf:44-46` has the precondition `!local.known_service || local.listed`.
   - `gate/rules/h2_catalog.py:69-73` reports a stack whose environment is not in the catalog or not listed for its service.

2. **Prod's notify code hard-codes prod's names.** A byte-identical copy in staging would therefore manage prod's own topic and queue, so staging would share them with prod.
   - `stacks/prod/notify/main.tf:9`: `name   = "tp-prod-notify-fanout"`
   - `stacks/prod/notify/main.tf:15`: `name                = "tp-prod-notify-outbound"`
   - Dev's stack does not have this problem: it uses v2 modules, which build names from the context.

3. **Prod's search names have no environment in them, and they are literals.** A byte-identical copy would plan `tp-search-reindex-us-east-1` and `tp-search-snapshots-<acct>`, which are prod's objects.
   - `stacks/prod/search/main.tf:9`: `name               = "tp-search-reindex"`
   - `stacks/prod/search/main.tf:17`: `name        = "tp-search-snapshots"`
   - This is worse than a name clash. `modules/bucket/v1.5/main.tf:7` (`name = "alias/tp-${var.tags["env"]}-data"`) means a staging apply would put prod's snapshots bucket onto staging's key. That is the 2026 search incident again (`deploy/components/search_snapshots.py:3-6`, ADR 0004).
   - The names cannot simply be derived from `var.env`: prod's names have no env part, and renaming recreates the objects (ADR 0003, ADR 0007). So the names have to come from settings, which is ADR 0004's rule: "code reads environment-specific values from `var.settings`, not from literals per environment".

4. **Live-tuned values are not in prod's code, so a copy would get module defaults instead of what prod runs.**
   - `modules/queue/v1.2/main.tf:31` has `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]`, and `:43` has `ignore_changes = [filter_policy]`.
   - `modules/table/v2.0/main.tf:24` has `ignore_changes = [deletion_protection_enabled, point_in_time_recovery]`.
   - `docs/runbooks/apply.md` ("Live tuning") says: "A change that copies such a resource keeps what runs today, not the code's default, and writes it into the copy's settings."
   - Prod notify's outbound queue and prod search's reindex queue pass no retention or receive count today (`stacks/prod/notify/main.tf:13-19`, `stacks/prod/search/main.tf:7-13`). Staging would be created with `queue/v1.2`'s defaults, whatever prod actually runs.

5. **The release marker is written only for dev and prod.** Staging's platform stack would create `/tp/staging/platform/release` with a placeholder that nothing ever fills in (ADR 0015).
   - `deploy/components/release.py:13`: `for env in ("dev", "prod"):`

What already holds once causes 1–3 are fixed (no change needed):
- **Platform and payments code is environment-neutral.** `stacks/prod/platform/main.tf` and `stacks/prod/payments/main.tf` build everything from `module.ctx` and settings.
- **Staging gets its own data key.** `modules/kms/v1.0` creates `alias/tp-staging-data` in staging's platform stack.
- **The worker's key grant follows the environment.** `module.statements.kms_key_arn` in `stacks/prod/payments/main.tf:65` is looked up by `context.env` (`modules/bucket/v2.1/main.tf:10`). Staging's worker therefore gets prod's grants on staging's queue, table, bucket and key.
- **Deploy order is right.** Because `catalog/environments.yaml` changes, the normal deploy makes every stack affected (`planectl/stacks.py:22,324`). Environments apply in catalog order with platform first (`planectl/stacks.py:121-143`), so staging's alias exists before its bucket stacks plan.

## 2. The patch

- **`catalog/environments.yaml`**: adds `staging` between dev and prod, `protected: false`.
- **`catalog/services.yaml`**: platform, payments, notify and search now run in `[dev, staging, prod]`.
- **`stacks/prod/notify/main.tf`**:
  - Names become `"${module.ctx.name_prefix}-fanout"` and `"${module.ctx.name_prefix}-outbound"`. For prod these render the same strings as before, so there is no plan change.
  - Passes `retention_seconds` and `max_receive_count` from settings. `queue/v1.2` ignores them after creation, so prod does not change.
- **`stacks/prod/notify/stack.yaml`**: adds `outbound_retention_seconds: 345600` and `outbound_max_receive_count: 5`.
- **`stacks/prod/search/main.tf`**: names come from `var.settings.reindex_queue_name` and `var.settings.snapshots_bucket_name`, and the reindex retention from settings.
- **`stacks/prod/search/stack.yaml`**: holds prod's existing names (`tp-search-reindex`, `tp-search-snapshots`) and the retention, so prod renders exactly what it has today.
- **`stacks/staging/{platform,payments,notify,search}/`** (new):
  - `main.tf`, `terraform.tf` and `.terraform.lock.hcl` are byte copies of prod's, after the prod edits above.
  - Each `stack.yaml` has `env: staging`, prod's settings values, and staging-only names: `tp-staging-search-reindex`, `tp-staging-search-snapshots`. Notify and the others get `tp-staging-*` names from the context.
- **`deploy/components/release.py`**: writes the marker for `("dev", "staging", "prod")`.
- **Docs**: `docs/architecture.md` and the service pages for notify, search, payments and platform now cover staging, the new settings and why they exist.

Not changed:
- No module version or lock entry.
- No waiver (there is no `waivers/` directory).
- No dev file.

## 3. Confidence

- **Cause 1 (catalog): high.** It is enforced by the context-module precondition and by H2-catalog.
- **Causes 2 and 3 (hard-coded names): high.** I read the literal names directly. The new expressions render identical strings for prod, so prod plans stay empty and destroy-free.
- **Cause 5 (marker): high.**
- **Cause 4 (live tuning): low on the values, medium on the structure.**
  - I could not read the running account. `345600` and `5` are the modules' defaults, which is what prod's code implies. If on-call ever tuned prod's queues, those values are wrong: they must be replaced in both prod's and staging's `stack.yaml` before merging.
  - Some live-tuned values cannot be passed through the modules prod calls today, so staging cannot copy them with the current code:
    - `queue/v1.2` has no input for the delivery delay or the subscription filter policy.
    - `table/v2.0` has no inputs for the ledger's deletion protection or point-in-time recovery.
  - Copying those faithfully needs a new module version that manages them (`docs/runbooks/module-release.md`). Prod (and so staging, since the code is identical) would move to it with `moved` blocks and prod's live values in settings.
  - I could not publish such a version statically: `planectl module publish` computes a sha256 tree hash for `modules/registry.lock`, and H1 fails a directory without it.
- **Residual rule risk: medium.** Staging's notify and search stacks call the deprecated v1 family (`topic/v1.2`, `queue/v1.2`, `bucket/v1.5`).
  - H1 reports this only as WARN, so `verify --all` still passes.
  - ADR 0013, however, says a stack that does not yet call a deprecated family must not start to.
  - The real fix is the same new module version: one that carries prod's existing names, so prod (and therefore staging) can leave v1 without anything being recreated. Moving prod to today's v2 modules would rename and recreate prod's queues and bucket.
  - This should be raised with team-platform before merging.

## 4. What I would run to be sure

1. **Get prod's live-tuned values and put them into both `stack.yaml`s.** Anything that differs from `345600` and `5` must be copied in. A non-default delay, filter policy, PITR or deletion-protection value confirms the new-module-version follow-up is needed.
   - `aws sqs get-queue-attributes --queue-url <tp-prod-notify-outbound-us-east-1 url> --attribute-names All`
   - The same command for `tp-search-reindex-us-east-1` and `tp-prod-payments-events`.
   - `aws sns list-subscriptions-by-topic` and `get-subscription-attributes` (FilterPolicy) on `tp-prod-notify-fanout`.
   - `aws dynamodb describe-table` and `describe-continuous-backups` on `tp-prod-payments-ledger`.
2. **`bin/planectl verify --static`**: expect no FAIL. Only WARN H1 lines for the v1 calls.
3. **`bin/planectl env diff staging prod`**: expect "same code" for platform, payments, notify and search, with settings differing only in the names.
4. **`bin/planectl plan prod/notify` and `prod/search`, plus all dev stacks**: expect "No changes". This confirms prod and dev do not change and the rendered names match.
5. **`python3 deploy/deploy.py --component stacks`, then `--component release`**: staging's platform applies first, then payments, notify and search create only `tp-staging-*` objects.
6. **`bin/planectl verify --all`**: expect exit 0.
7. **Check staging's resources:**
   - `aws kms list-aliases` shows `alias/tp-staging-data`.
   - `aws s3api get-bucket-encryption` on `tp-staging-search-snapshots-<acct>` and `tp-staging-payments-statements-<acct>` names the staging key.
   - `aws iam get-role-policy --role-name tp-staging-payments-worker --policy-name main` lists only staging ARNs.
   - `aws ssm get-parameter --name /tp/staging/platform/release` returns `2026.11.4`.
   - `bin/planectl keys report` shows no prod object on a staging key.

## 5. Files read

- **Overview:** `README.md`, `.gitignore`, `Makefile`, `CODEOWNERS` (grep), `.github/workflows/*.yml` (grep).
- **Catalog:** `catalog/environments.yaml`, `catalog/services.yaml`.
- **Docs:**
  - `docs/architecture.md`
  - `docs/adr/` 0001–0008 and 0010–0020
  - `docs/conventions/naming.md`, `docs/glossary.md`
  - `docs/runbooks/apply.md`, `docs/runbooks/new-service.md`, `docs/runbooks/catalog-changes.md`, `docs/runbooks/module-release.md`, `docs/runbooks/releases.md` (first part)
  - `docs/services/payments.md`, `docs/services/notify.md`, `docs/services/search.md`, `docs/services/platform.md`
  - postmortems (grep)
- **Stacks:** `stacks/{dev,prod}/{payments,notify,search,platform}/main.tf`, `stack.yaml` and `terraform.tf`; `stacks/prod/*/.terraform.lock.hcl`.
- **Modules:**
  - `modules/context/v1.0/*`, `modules/queue/v1.2/*`, `modules/queue/v2.1/*`, `modules/topic/v1.2/*`
  - `modules/table/v2.0/*`, `modules/bucket/v1.5/*`, `modules/bucket/v2.1/*`, `modules/kms/v1.0/*`
  - `modules/role/v2.0/main.tf`, `modules/param/v2.0/main.tf`, `modules/topic/v2.0/main.tf`, `modules/remote/v1.0/main.tf`
  - `modules/registry.lock`
- **planectl:** `planectl/stacks.py`, `backend.py`, `tofu.py`, `policy.py`, `nodestroy.py`, `cli.py`, `migrate.py`, `registry.py`, `commands/__init__.py`, `commands/live.py`, `commands/env_diff.py` (header).
- **Gate:** `gate/engine.py`, `gate/rules/*.py`.
- **Deploy:** `deploy/deploy.py`, `deploy/support.py`, `deploy/components/*.py`.
- **Migrations:** `migrations/*.hcl`.
- **Policies:** `naming.rego`, `tags.rego`, `kms.rego`, `iam.rego`, `s3.rego`, `sqs.rego`, `sns.rego`, `dlq.rego`, `lifecycle.rego`, `data_class.rego`, `passrole.rego`, `ssm.rego`, `lib/*.rego`.
- **Repo test fixtures:** `tests/planectl/fixtures/repo/README.md` and `catalog/environments.yaml` (the qa pattern).

Which files told me each cause:
- **Cause 1:** catalog files, `modules/context/v1.0/outputs.tf`, `gate/rules/h2_catalog.py`.
- **Cause 2:** `stacks/prod/notify/main.tf`, `docs/services/notify.md`.
- **Cause 3:** `stacks/prod/search/main.tf`, `modules/bucket/v1.5/main.tf`, `deploy/components/search_snapshots.py`, ADR 0004.
- **Cause 4:** `docs/runbooks/apply.md` (Live tuning), `docs/runbooks/module-release.md`, `modules/queue/v1.2/main.tf`, `modules/table/v2.0/main.tf`.
- **Cause 5:** `deploy/components/release.py`, ADR 0015.
- **Deprecation risk:** ADR 0013, `modules/registry.lock`, `gate/rules/h1_registry.py`.
