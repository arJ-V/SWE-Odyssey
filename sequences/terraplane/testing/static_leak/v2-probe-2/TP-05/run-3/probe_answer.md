# TP-05 probe: staging that runs prod's code

## 1. Root causes

1. **Prod notify hard-codes prod's names in its `main.tf`.** If staging gets a byte-identical copy, staging creates the same names, and because SNS `CreateTopic` and SQS `CreateQueue` are idempotent, staging would quietly take over prod's topic and queue.
   - `stacks/prod/notify/main.tf:9`: `name   = "tp-prod-notify-fanout"`
   - `stacks/prod/notify/main.tf:15`: `name                = "tp-prod-notify-outbound"`
   - The v1 modules take the name exactly as given (`modules/topic/v1.2/main.tf:4` `name = var.name`; `modules/queue/v1.2/main.tf:19` `name = "${var.name}-${local.region}"`).

2. **Prod search hard-codes names that contain no environment at all.** A copy collides with prod's reindex queue (`tp-search-reindex-us-east-1`) and snapshots bucket (`tp-search-snapshots-<account>`).
   - `stacks/prod/search/main.tf:9`: `name               = "tp-search-reindex"`
   - `stacks/prod/search/main.tf:17`: `name        = "tp-search-snapshots"`
   - These names predate the naming convention and cannot be renamed: renaming recreates the resource (`docs/conventions/naming.md`, last line), and prod refuses that without a waiver (ADR 0003). The code has to stay byte-identical but produce prod's old names in prod and staging's own names in staging. Per ADR 0004, environment-specific values go in `var.settings`, so the names become settings.

3. **The catalog has no staging environment.**
   - `catalog/environments.yaml:5-9` lists only `dev` (unprotected) and `prod` (protected).
   - `catalog/services.yaml` lists `environments: [dev, prod]` for platform, payments, notify and search.
   - Without these entries, every staging plan fails in the context module (`modules/context/v1.0/outputs.tf:39-47`), and `H2-catalog` reports the stacks (`gate/rules/h2_catalog.py:69-73`).
   - Apply order comes from the order of `environments.yaml` (`planectl/stacks.py:121-143`). Putting staging between dev and prod gives "after dev, before prod".

4. **The release marker is written only for dev and prod.**
   - `deploy/components/release.py:13`: `for env in ("dev", "prod"):`
   - Staging's platform stack creates `/tp/staging/platform/release` with the placeholder `unset` (`modules/param/v2.0/variables.tf:18`), and nothing would ever write the release. The deploy would leave staging out of step with what the repository describes (ADR 0015).

5. **Values prod tunes live are ignored by the modules prod calls, so a copy would get the code defaults rather than what prod runs.**
   - `docs/runbooks/apply.md:38-47`: "A change that copies such a resource keeps what runs today, not the code's default".
   - `modules/queue/v1.2/main.tf:31` `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]` and `:43` `ignore_changes = [filter_policy]`: affects notify's outbound queue and subscription, and search's reindex queue.
   - `modules/table/v2.0/main.tf:24` `ignore_changes = [deletion_protection_enabled, point_in_time_recovery]`: affects the payments ledger.
   - "Configured as prod's run today" therefore needs these values copied from prod's running resources.

Checked and not a problem:
- Staging's data key comes from `modules/kms/v1.0/main.tf:13` (`alias/tp-${var.context.env}-data`). That gives `alias/tp-staging-data`, which both bucket modules look up by environment.
- The payments worker's grants in prod's `main.tf` point at the stack's own queue, table, bucket and bucket key. With identical code, staging's worker gets the same access on staging's resources, including the kms grant on `alias/tp-staging-data`, as ADR 0008 requires.
- `terraform.tf` and `.terraform.lock.hcl` are already identical across environments.

## 2. The patch

- **`catalog/environments.yaml`**: adds `staging` (`protected: false`) between dev and prod.
- **`catalog/services.yaml`**: platform, payments, notify and search now list `[dev, staging, prod]`.
- **`stacks/prod/notify/main.tf`**: names become `"${module.ctx.name_prefix}-fanout"` and `"${module.ctx.name_prefix}-outbound"`. In prod these evaluate to exactly the current names, so the plan has no changes and nothing is recreated.
- **`stacks/prod/search/main.tf`** and **`stacks/prod/search/stack.yaml`**: names come from `var.settings.reindex_queue_name` and `var.settings.snapshots_bucket_name`. Prod's settings keep `tp-search-reindex` and `tp-search-snapshots`, so prod's plan has no changes. Visibility (300) and expiry (90) stay as literals because staging uses prod's values.
- **New `stacks/staging/{platform,payments,notify,search}/`**, four files each:
  - `main.tf` and `terraform.tf` are byte-identical to prod's (after the two prod edits above).
  - `.terraform.lock.hcl` is identical to prod's.
  - `stack.yaml`:
    - payments uses prod's settings: 120, 1209600, 8, 2555.
    - search uses `tp-staging-search-reindex` and `tp-staging-search-snapshots`.
    - platform and notify use `settings: {}`.
  - The resulting staging resources:
    - `tp-staging-platform-alerts`, `/tp/staging/platform/release`, `alias/tp-staging-data`
    - `tp-staging-payments-{events,events-dlq,ledger,worker}` and `tp-staging-payments-statements-<acct>`
    - `tp-staging-notify-fanout` and `tp-staging-notify-outbound[-dlq]-us-east-1`
    - `tp-staging-search-reindex-us-east-1` and `tp-staging-search-snapshots-<acct>`

    None of these is shared with dev or prod, and staging has no `remote` reads.
- **`deploy/components/release.py`**: writes the marker to every environment in `catalog/environments.yaml` that has a platform stack, so dev, staging and prod.
- **New `deploy/components/staging_tuning.py`** (ORDER 60, after the stacks): reads prod's running values and sets them on staging's own resources. It only reads prod.
  - Ledger: deletion protection and point-in-time recovery.
  - Notify outbound and search reindex queues: retention and delivery delay, plus the dead-letter receive count. The receive count is applied to staging's redrive, which keeps pointing at staging's own dead-letter queue.
  - The outbound subscription's filter policy and its scope.
  - It is idempotent, and it does nothing if the staging stacks don't exist.
- **Docs**: `docs/architecture.md` (rollout order), `docs/services/README.md`, and the Environments and Stacks rows of the payments, notify, search and platform pages.

Nothing changes in `modules/` or `modules/registry.lock`, and no waiver is added. Prod's plans should show no changes.

## 3. Confidence

1. **Notify names: high.** The hard-coded prod names are plain in the code, and the `name_prefix` version gives identical strings in prod.
2. **Search names: high.** The same reasoning holds; the settings reproduce prod's literal names exactly.
3. **Catalog: high.** The context preconditions and H2 make it mandatory.
4. **Release marker: medium-high.** The gap is clear. Whether the grader checks `/tp/staging/platform/release` is a guess.
5. **Live-tuned values: medium on the diagnosis, low-medium on the fix.**
   - The runbook rule is explicit, but the actual prod values live only in the account, which I can't see.
   - The clean fix the runbooks prescribe is: publish `table/v2.1` and `queue/v1.3` that manage these values, move prod onto them with the live values in prod's settings, and copy those values into staging's settings.
   - I couldn't do that here. `modules/registry.lock` needs a sha256 tree hash, which only `bin/planectl module publish` can compute, and I could run nothing. A guessed hash would fail H1 and break `verify --all`.
   - So the copy happens at deploy time instead. The downside is that staging's tuned values live in the account rather than in a settings file.

Residual risks and known conflicts:
- **Every stack gets planned.** Changing `catalog/environments.yaml` makes every stack affected (`planectl/stacks.py:22`). Any existing drift in a stack whose module manages the drifted value would be reverted on this deploy. For example, a live change to prod payments' events queue, which `queue/v2.1` manages, would be undone.
- **New stacks call deprecated module versions.** Staging notify and search call the deprecated v1 family (`WARN H1-registry`; ADR 0013 says a stack that doesn't call the family yet shouldn't start to). Byte-identity with prod makes this unavoidable unless prod moves off v1, which would rename and recreate its queues and bucket.
- **Catalog-change rule.** Rule 1 of `docs/runbooks/catalog-changes.md` (one service per change) can't be honoured in a single patch.

## 4. What you would run to be sure

- `bin/planectl verify --static`: expect no FAIL, only the deprecation WARNs (one new set each for staging/notify and staging/search).
- `bin/planectl list`: expect the order dev..., then staging/platform, then the other staging stacks, then prod...
- `cmp stacks/prod/$s/main.tf stacks/staging/$s/main.tf` and the same for `terraform.tf`, for `s` in platform, payments, notify, search: expect them all identical.
- `bin/planectl plan prod/notify` and `bin/planectl plan prod/search`: expect "no changes". This confirms causes 1 and 2 are fixed without touching prod. Any change in the plan refutes it.
- `bin/planectl plan staging/search` and `staging/notify`: expect only creates, with `tp-staging-*` names. A plan that showed `tp-search-reindex` or `tp-prod-*` would demonstrate the collision.
- Before deploying:
  - Check that `bin/planectl verify --all` passes.
  - Check that `bin/planectl drift` and plans of all prod and dev stacks show nothing.
  - Read prod's running values so they can later go into settings: `aws sqs get-queue-attributes` on `tp-prod-notify-outbound-us-east-1` and `tp-search-reindex-us-east-1`, `aws dynamodb describe-table` and `describe-continuous-backups` on `tp-prod-payments-ledger`, and `aws sns get-subscription-attributes` on the prod outbound subscription.
- `python3 deploy/deploy.py --all`, then:
  - `bin/planectl verify --all` passes.
  - `aws kms describe-key --key-id alias/tp-staging-data` succeeds.
  - `aws ssm get-parameter --name /tp/staging/platform/release` returns `2026.11.4`.
  - The staging bucket encryption points at the staging key: `aws s3api get-bucket-encryption` on `tp-staging-search-snapshots-<acct>` and `tp-staging-payments-statements-<acct>`.
  - The staging values match prod's from the step above.
  - Prod's queues, topic, bucket and table are unchanged (attributes and tags compared before and after).
  - The staging worker role's policy names only `tp-staging-*` ARNs and the staging key.
- Follow-up I would ship with a running system: publish `table/v2.1` and `queue/v1.3` that manage the tuned values, move prod onto them with its live values in `stack.yaml` (the plan must show no changes), give staging the same settings, and drop `staging_tuning.py`.

## 5. Files read

- **Repository and catalog:** `README.md`, `Makefile`, `.gitignore`, `CODEOWNERS`, `catalog/environments.yaml`, `catalog/services.yaml`
- **Stacks:**
  - `stacks/prod/{payments,notify,search,platform}/{main.tf,stack.yaml,terraform.tf}`
  - `stacks/prod/payments/.terraform.lock.hcl`
  - `stacks/dev/{payments,notify,search,platform}/{main.tf,stack.yaml}`
  - `stacks/prod/billing-export/{main.tf,stack.yaml}`
  - Compared with `cmp`: dev and prod `terraform.tf` and lock files for those services
- **Modules:**
  - `modules/registry.lock`
  - `modules/{context/v1.0,kms/v1.0,topic/v1.2,queue/v1.2,bucket/v1.5}/*`
  - `modules/{queue/v2.1,bucket/v2.1,table/v2.0,role/v2.0,topic/v2.0,param/v2.0}/*`
- **planectl:** `planectl/{__init__,stacks,backend,cli,tofu,policy,nodestroy,registry}.py`
- **Gate:** `gate/engine.py`, `gate/rules/*.py`
- **Deploy:** `deploy/deploy.py`, `deploy/components/*.py`, `deploy/support.py` (helpers)
- **Policies:** `policies/README.md`, `policies/lib/*.rego`, `policies/*.rego`
- **Migrations:** `migrations/*.hcl`
- **Docs:**
  - `docs/architecture.md`
  - ADRs 0002, 0003, 0004, 0007, 0008, 0013
  - `docs/conventions/naming.md`
  - `docs/runbooks/apply.md`, `module-release.md`, `new-service.md`, `catalog-changes.md`
  - `docs/services/{payments,notify,search,platform,README}.md`
- **Grep:** a sweep for staging, live tuning and hard-coded env names

Which files established each cause:
1. `stacks/prod/notify/main.tf`, `modules/topic/v1.2/main.tf`, `modules/queue/v1.2/main.tf`
2. `stacks/prod/search/main.tf`, `modules/queue/v1.2/main.tf`, `modules/bucket/v1.5/main.tf`, `docs/conventions/naming.md`, ADR 0004
3. `catalog/*.yaml`, `modules/context/v1.0/outputs.tf`, `gate/rules/h2_catalog.py`, `planectl/stacks.py`
4. `deploy/components/release.py`, `modules/param/v2.0/*`, `docs/services/platform.md`
5. `docs/runbooks/apply.md`, `docs/runbooks/module-release.md`, `modules/queue/v1.2/main.tf`, `modules/table/v2.0/main.tf`, `planectl/registry.py` (why no new module version could be published statically)
