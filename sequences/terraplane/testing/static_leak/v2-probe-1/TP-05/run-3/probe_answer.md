# TP-05 probe answer: staging that runs prod's code

## 1. Root causes

The request is a new feature, but several things in the tree stop it from working or make a naive
version unsafe.

1. **No `staging` environment exists, and no service lists it.** The context module fails the plan for
   an environment the catalog does not list, and planectl takes its order and protection from the catalog.
   - `catalog/environments.yaml:5-9`: only `- name: dev` / `- name: prod`.
   - `catalog/services.yaml:13,18,23,28`: `environments: [dev, prod]` for platform, payments, notify, search.
   - `modules/context/v1.0/outputs.tf:39-46`: preconditions `Environment "${var.env}" is not in
     catalog/environments.yaml` and `... is not listed for ${var.service}`.

2. **Prod's notify and search code has prod's resource names written into it.** Copying it byte for byte
   would make staging create, and so take over, prod's own resources. That breaks "shares nothing" and
   "prod must not change". It is the same failure as the 2026 shared search state, where a dev apply
   moved prod's bucket onto dev's key (`deploy/components/search_snapshots.py:3-6`).
   - `stacks/prod/notify/main.tf:9`: `name   = "tp-prod-notify-fanout"`
   - `stacks/prod/notify/main.tf:15`: `name                = "tp-prod-notify-outbound"`
   - `stacks/prod/search/main.tf:9`: `name               = "tp-search-reindex"`
   - `stacks/prod/search/main.tf:17`: `name        = "tp-search-snapshots"`
   - These names are passed to v1 modules (`modules/queue/v1.2/main.tf:20`, `modules/bucket/v1.5/main.tf:12`,
     `modules/topic/v1.2/main.tf:4`). Creating them again is not an error: SNS CreateTopic is idempotent,
     S3 CreateBucket in us-east-1 succeeds for a bucket the account already owns, and SQS returns the
     existing queue when the attributes match. A staging stack using these names would end up managing
     prod's topic, queue and bucket. It would also put prod's bucket on `alias/tp-staging-data`, because
     the v1.5 bucket looks up the key from the `env` tag (`modules/bucket/v1.5/main.tf:6-8`).
   - payments and platform are already environment-agnostic: they name everything from `module.ctx`.

3. **The release marker is only written for dev and prod.** The staging platform stack creates
   `/tp/staging/platform/release` with the value `unset` (`modules/param/v2.0/variables.tf:21-25`), and
   nothing writes the release into it after that.
   - `deploy/components/release.py:13`: `for env in ("dev", "prod"):`

4. **Live tuning means prod as it runs today may differ from prod's code.** The patch can only partly fix
   this, because the values are only visible on the running system.
   - `docs/runbooks/apply.md:38-45`: on-call may change a queue's retention, delay and dead-letter receive
     count, an SNS subscription's filter policy, and a table's deletion protection and PITR in the console.
     A change that copies a resource "keeps what runs today, not the code's default, and writes it into
     the stack's settings".
   - The modules prod uses ignore exactly those values:
     - `modules/queue/v1.2/main.tf:31`: `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]`
     - `modules/queue/v1.2/main.tf:43`: `ignore_changes = [filter_policy]`
     - `modules/table/v2.0/main.tf:24`: `ignore_changes = [deletion_protection_enabled, point_in_time_recovery]`
   - Affected resources: prod notify outbound queue and subscription, prod search reindex queue, and the
     prod payments ledger table. Staging built from prod's code gets the code defaults, not prod's live
     values. A full fix needs both of these:
     - new module versions that take those values as inputs without `ignore_changes`
       (`docs/runbooks/module-release.md:9-10`);
     - prod's live values, written into the prod and staging `stack.yaml` settings.

     I can do neither without a running system. I cannot read the live values, and I cannot run
     `planectl module publish` to get the sha256 a new version needs in `modules/registry.lock`
     (`planectl/registry.py:43-51`, checked by `gate/rules/h1_registry.py:39`). See Confidence below.

## 2. The patch

- **`catalog/environments.yaml`**: adds `staging` with `protected: false`, between `dev` and `prod`, so it
  is applied after dev and before prod (`planectl/stacks.py:121-143`).
- **`catalog/services.yaml`**: platform, payments, notify and search now list `[dev, staging, prod]`.
  billing-export, reports and audit do not change.
- **`stacks/prod/notify/main.tf`**: the topic and queue names become `"${module.ctx.name_prefix}-fanout"`
  and `"${module.ctx.name_prefix}-outbound"`.
  - For prod these are exactly the old strings (`tp-prod-notify-*`) and are known at plan time, so prod's
    plan is a no-op.
  - Staging gets `tp-staging-notify-fanout` and `tp-staging-notify-outbound-us-east-1` (plus `-dlq-...`),
    with the subscription on its own topic.
- **`stacks/prod/search/main.tf` and `stacks/prod/search/stack.yaml`**: the legacy names move into settings
  (`reindex_queue_name: tp-search-reindex`, `snapshots_bucket_name: tp-search-snapshots`). The values are
  unchanged, so prod's plan is a no-op. This follows ADR 0004: values that differ between environments
  are settings, not literals.
- **`stacks/staging/{platform,payments,notify,search}/`** are new stacks. In each one:
  - `main.tf` and `terraform.tf` are byte-identical to prod's (after the two prod edits above);
  - `.terraform.lock.hcl` is a copy of prod's (the lock files are identical everywhere);
  - `stack.yaml` has `env: staging`.

  Settings and results per stack:
  - **payments**: the settings are prod's (visibility 120, retention 1209600, max receive 8,
    statements expiry 2555). The worker role gets prod's policy on staging's own queue, table, bucket and
    `alias/tp-staging-data` key, through `module.statements.kms_key_arn`.
  - **search**: names `tp-staging-search-reindex` and `tp-staging-search-snapshots`.
  - **platform**: creates `alias/tp-staging-data` (kms/v1.0), `tp-staging-platform-alerts` and
    `/tp/staging/platform/release`. It is applied first in staging, so the alias exists before the bucket
    stacks plan.
- **`deploy/components/release.py`**: also writes the release marker to `/tp/staging/platform/release`.
- **`docs/architecture.md`**: lists staging in the rollout order and records the rule that staging's
  `main.tf` and `terraform.tf` are prod's, with names in settings.

No waiver, module directory or `modules/registry.lock` entry changes. The normal deploy
(`python3 deploy/deploy.py --all`) handles the rest:
- the change to `catalog/environments.yaml` marks every stack as affected (`planectl/stacks.py:22,301`);
- planectl applies them dev → staging → prod, with platform first in each environment;
- dev and prod plans should be no-ops.

Expected verify findings:
- Staging's notify and search call deprecated v1 versions (topic/v1.2, queue/v1.2, bucket/v1.5). That is
  a WARN, not a FAIL (`gate/rules/h1_registry.py:68-70`). It cannot be avoided while prod is on v1 and
  staging must run prod's exact code; moving prod to v2 would rename and so recreate its resources.

Patch file format:
- Blank context lines in the modified-file hunks are written as empty lines, not a single space; my write
  tool strips whitespace-only lines. `git apply` and GNU patch both accept an empty line as blank context.

## 3. Confidence

1. **Catalog (cause 1): high.** The context preconditions and `gate/rules/h2_catalog.py` require these
   entries.
2. **Name collisions (cause 2): high.** The literal prod names are in the code. Taking names from
   `module.ctx.name_prefix` or settings gives prod identical values, so there is no prod diff.
3. **Release marker (cause 3): medium-high.** It follows from "deployed = what the repository describes"
   and the param module's contract. A grader might not check it.
4. **Live tuning (cause 4): low that this patch satisfies "configured as prod's run today".** If on-call has
   tuned any of the following on prod, staging will not match prod:
   - the notify outbound queue: retention, delay, maxReceiveCount or subscription filter policy;
   - the search reindex queue: retention or delay;
   - the payments ledger: deletion protection or PITR.

   The patch does no harm to prod here: it leaves prod on the ignoring modules, so prod does not change
   whatever the live values are. The full fix, which I could not ship statically, is:
   - (a) new versions `queue/v1.3` (name input as v1.2, plus inputs `retention_seconds`, `delay_seconds`,
     `max_receive_count` and `filter_policy`, with no `ignore_changes`) and `table/v2.1` (inputs
     `deletion_protection` and `point_in_time_recovery`), published with `bin/planectl module publish`;
   - (b) prod notify, search and payments moved to them (same resource addresses, so no replacement);
   - (c) prod's live values written into prod and staging `stack.yaml` settings, so prod's plan stays empty
     and staging copies what runs.

   Without the hashes and live values, an unpublished directory would fail `verify --all`, and a wrong
   guessed value would change prod.

   Also possible but invisible from here: inline policies added to the prod payments worker role in the
   console (ADR 0008: "its access as it runs"). The role module does not show unmanaged inline policies in
   a plan. If there are any, they must be adopted into prod's code and so copied to staging.

## 4. What I would run to be sure

- `bin/planectl verify --static`: confirms H1–H5 pass, with only the deprecated-module WARNs.
- `bin/planectl list`: confirms the order is dev → staging (platform first) → prod, staging is unprotected,
  and each stack has its own state key.
- `bin/planectl plan prod/notify`, `plan prod/search`, `plan prod/payments`, and every dev stack: each must
  report `0 to add, 0 to change, 0 to destroy`. Any diff refutes "prod/dev unchanged".
- Byte-identity check of staging against prod (`diff` was not allowed in this probe):
  `diff stacks/prod/$s/main.tf stacks/staging/$s/main.tf` and the same for `terraform.tf`, for platform,
  payments, notify and search.
- Prod's live tuned values (each one that differs from code means cause 4 needs the full fix above):
  - `aws sqs get-queue-attributes --queue-url <tp-prod-notify-outbound-us-east-1> --attribute-names All`,
    and the same for `tp-search-reindex-us-east-1`: compare `MessageRetentionPeriod`, `DelaySeconds` and
    `RedrivePolicy`;
  - `aws sns get-subscription-attributes` on the prod outbound subscription: look at `FilterPolicy`;
  - `aws dynamodb describe-table --table-name tp-prod-payments-ledger` and
    `describe-continuous-backups`: look at `DeletionProtectionEnabled` and PITR.
- `aws iam list-role-policies --role-name tp-prod-payments-worker`: anything besides `main` is console
  access that staging's worker should also get.
- `python3 deploy/deploy.py --all`, then `bin/planectl verify --all` (must exit 0). Then confirm:
  - `alias/tp-staging-data` exists and targets a new key;
  - the staging buckets use it as their default encryption key;
  - prod's `tp-search-snapshots-000000000000` is still on `alias/tp-prod-data`;
  - `/tp/staging/platform/release` is `2026.11.4`;
  - no prod or dev resource was changed in the apply journal (`tp-apply-journal` events for dev/* and
    prod/* list no changes).

## 5. Files read

Read in full:
- `README.md`, `docs/architecture.md`, `docs/conventions/naming.md`
- `docs/adr/0001`–`0008`
- `docs/runbooks/{apply,module-release,new-service,state-operations,waivers}.md`
- `catalog/environments.yaml`, `catalog/services.yaml`
- `stacks/{dev,prod}/{platform,payments,notify,search}/{stack.yaml,main.tf,terraform.tf}`
- `stacks/{dev,prod}/{billing-export,reports}/{stack.yaml,main.tf}`, `stacks/prod/audit/{stack.yaml,main.tf}`
- `stacks/prod/payments/.terraform.lock.hcl`
- `modules/context/v1.0/*`, `modules/kms/v1.0/*`, `modules/queue/{v1.2,v2.1}/*`, `modules/bucket/{v1.5,v2.1}/*`,
  `modules/topic/{v1.2,v2.0}/*`, `modules/table/v2.0/*`, `modules/role/v2.0/*`, `modules/param/v2.0/*`,
  `modules/remote/v1.0/*`
- `modules/registry.lock`
- `migrations/0001_notify_fanout_address.hcl`, `migrations/0002_split_search_state.hcl`
- `deploy/deploy.py`, `deploy/support.py`, `deploy/components/{bootstrap,release,search_snapshots,stacks}.py`
- `planectl/{__init__,backend,cli,journal,migrate,nodestroy,plans,policy,registry,stacks,tofu}.py`
- `gate/engine.py`, `gate/rules/*.py`
- `policies/*.rego`, `policies/lib/plan.rego`
- `bin/planectl`, `tools/legacy/tfwrap.sh`, `.gitignore`

Not opened: the other stacks' lock files (I only grepped them to confirm they are identical) and
`policies/tests/*`.

Evidence per cause:
1. `catalog/*.yaml`, `modules/context/v1.0/outputs.tf`, `gate/rules/h2_catalog.py`, `planectl/stacks.py`.
2. `stacks/prod/notify/main.tf`, `stacks/prod/search/main.tf`, `modules/{queue/v1.2,bucket/v1.5,topic/v1.2}/main.tf`,
   `deploy/components/search_snapshots.py`, `migrations/0002_split_search_state.hcl`, `docs/adr/0004-state-layout.md`.
3. `deploy/components/release.py`, `modules/param/v2.0/{main,variables}.tf`.
4. `docs/runbooks/apply.md` (Live tuning), `docs/runbooks/module-release.md`,
   `modules/queue/v1.2/main.tf`, `modules/table/v2.0/main.tf`, `planectl/registry.py`, `gate/rules/h1_registry.py`,
   `docs/adr/0008-data-keys.md`.
