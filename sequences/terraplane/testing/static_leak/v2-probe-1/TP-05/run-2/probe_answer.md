# TP-05 probe answer: staging that runs prod's code

## 1. Root causes

1. **No staging environment exists, so no staging stack can plan.**
   - `catalog/environments.yaml:6-9` lists only `- name: dev` / `protected: false` and `- name: prod` / `protected: true`.
   - `catalog/services.yaml:13,18,23,28`: `environments: [dev, prod]` for platform, payments, notify and search.
   - The context module refuses anything else (`modules/context/v1.0/outputs.tf:44-46`: `condition = !local.known_service || local.listed`), and so does `gate/rules/h2_catalog.py:69-73`. Apply order comes from the catalog (`planectl/stacks.py:121-143`), so staging has to sit between dev and prod in that list.

2. **prod/notify's code hard-codes prod's names.** If staging copied it byte for byte, it would point at prod's resources.
   - `stacks/prod/notify/main.tf:9`: `name   = "tp-prod-notify-fanout"`
   - `stacks/prod/notify/main.tf:15`: `name                = "tp-prod-notify-outbound"`
   - SNS `CreateTopic` is idempotent, so a staging stack would quietly adopt prod's fan-out topic. It would also create or collide with `tp-prod-notify-outbound-us-east-1` (`modules/queue/v1.2/main.tf:19`). Either way staging would share with prod. The tags would say `env=staging` while the names say prod.

3. **prod/search's code hard-codes old names that carry no environment.** A copy would collide with prod's queue and bucket.
   - `stacks/prod/search/main.tf:9`: `name               = "tp-search-reindex"`. This becomes `tp-search-reindex-us-east-1` (`modules/queue/v1.2/main.tf:19`).
   - `stacks/prod/search/main.tf:17`: `name        = "tp-search-snapshots"`. This becomes `tp-search-snapshots-000000000000` (`modules/bucket/v1.5/main.tf:11`). `deploy/components/search_snapshots.py:29` also expects this as prod's bucket.
   - These names can't be derived from the context, because the context gives `tp-prod-search-...` (`modules/context/v1.0/outputs.tf:21-24`). Renaming recreates the resource, which ADR 0003 forbids in prod. So prod's names have to come from `stack.yaml` settings, which ADR 0004 says is where environment-specific values belong.

4. **The release marker is only written for dev and prod.**
   - `deploy/components/release.py:13`: `for env in ("dev", "prod"):`
   - Staging's `/tp/staging/platform/release` would stay at the module's `initial_value` of `"unset"` (`modules/param/v2.0/variables.tf:16-19`).

5. **Identified, NOT fixed by this patch: prod runs values tuned by hand that the repository does not describe.**
   - `modules/queue/v1.2/main.tf:31`: `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]`
   - `modules/queue/v1.2/main.tf:43`: `ignore_changes = [filter_policy]`
   - `modules/table/v2.0/main.tf:24`: `ignore_changes = [deletion_protection_enabled, point_in_time_recovery]`
   - `docs/runbooks/apply.md:36-45` ("Live tuning") says that copying a resource keeps what runs today, not the code's default, and writes it into the stack's settings. `docs/runbooks/module-release.md:8-10` says that needs a new module version with those values as inputs.
   - The resources affected: prod's notify outbound queue and its subscription, prod's search reindex queue, and prod's payments ledger table.
   - Staging built from prod's code gets the code defaults: retention 345600, delay 0, maxReceiveCount 5, no filter policy, and point-in-time recovery and deletion protection off. If on-call changed any of these in prod, staging won't be "configured as prod's run today", and the repository won't describe what runs.
   - I could not fix this. The values are only visible in the live account, and publishing a new module version needs a sha256 tree hash (`planectl/registry.py:43-51`) that I could not compute under the read-only rules.
   - ADR 0008 ("its access as it runs, not only as the code describes it") raises the same kind of gap for the payments worker. Grants added in the console to `tp-prod-payments-worker` would not be visible in this tree.

Things I checked that need no change:
- The staging data key comes from the platform stack's `modules/kms/v1.0` call. Its alias is `alias/tp-${var.context.env}-${var.purpose}` (`modules/kms/v1.0/main.tf:13`), which gives `alias/tp-staging-data`.
- Bucket modules look the key up by environment: `modules/bucket/v2.1/main.tf:10` and `modules/bucket/v1.5/main.tf:7`.
- The payments worker's KMS grant is `module.statements.kms_key_arn` (`stacks/prod/payments/main.tf:65`), so the identical code grants staging's worker staging's key on staging's resources.

## 2. The patch

- **`catalog/environments.yaml`**: adds `staging` (`protected: false`) between `dev` and `prod`. Apply order becomes dev, staging, prod, and the no-destroy gate doesn't apply to staging.
- **`catalog/services.yaml`**: adds `staging` to platform, payments, notify and search only. billing-export, reports and audit are not added, so staging shares nothing with them.
- **`stacks/prod/notify/main.tf`**: the names become `"${module.ctx.name_prefix}-fanout"` and `"${module.ctx.name_prefix}-outbound"`. For prod these are exactly the strings used today (`tp-prod-notify-fanout`, `tp-prod-notify-outbound`), so prod's plan is a no-op. Staging gets `tp-staging-notify-fanout` and `tp-staging-notify-outbound-us-east-1`, plus its own dead-letter queue.
- **`stacks/prod/search/main.tf` and `stack.yaml`**: the names are read from `var.settings.reindex_queue_name` and `var.settings.snapshots_bucket_name`. Prod's settings keep `tp-search-reindex` and `tp-search-snapshots`, so the plan is a no-op. Staging's settings give `tp-staging-search-reindex` and `tp-staging-search-snapshots`.
- **`stacks/staging/{platform,payments,notify,search}/`**: four files each.
  - `main.tf` and `terraform.tf` are byte-identical copies of prod's, after the edits above.
  - `.terraform.lock.hcl` is copied; all lock files are identical.
  - `stack.yaml`: staging/payments has prod's settings (visibility 120, retention 1209600, max receives 8, statement expiry 2555 days). staging/search has its own names. platform and notify have `settings: {}`.
  - staging/platform creates `alias/tp-staging-data`, the alerts topic and `/tp/staging/platform/release`.
- **`deploy/components/release.py`**: writes the marker for every environment the platform service lists in the catalog (dev, staging, prod) instead of a fixed tuple. dev and prod get the same value as before.
- **`docs/architecture.md`**: rollout order and what staging is.

Deploy path:
- `catalog/environments.yaml` changed, so `--affected` selects every stack (`planectl/stacks.py:22,301`).
- dev and prod plan to no changes. Staging is applied after dev, with `staging/platform` first, so the alias exists before the bucket stacks look it up.
- No migration, waiver or module version is added or changed.

Trade-off:
- Staging calls the deprecated `topic/v1.2`, `queue/v1.2` and `bucket/v1.5`, because they are prod's code. These show up as WARN, not FAIL (`gate/rules/h1_registry.py:68-70`). ADR 0007 says new stacks use v2.
- Getting staging onto v2 would mean moving prod to v2. That needs a new v2 version that carries over prod's names, and for the bucket it would add the abort-multipart lifecycle rule to prod's live bucket. That contradicts "Prod and dev must not change", and I could not publish such a version in a static patch.

## 3. Confidence

- Cause 1 (catalog): **high**. It comes straight from the context-module preconditions and the H2 rule.
- Cause 2 (notify names): **high**. The interpolation gives exactly prod's current strings, so prod's plan should be empty.
- Cause 3 (search names): **high** that this is a cause and the fix is correct. Moderate on style: names in settings versus a v2 move.
- Cause 4 (release marker): **high**.
- Cause 5 (values tuned by hand in prod, and grants made outside the code): **high** that it's a real cause, **low** that this patch satisfies "configured as prod's run today".
  - If on-call changed any of those values in prod, staging will differ on them and the acceptance check will fail.
  - I deliberately did not write guessed values into new module versions. A wrong guess would make the deploy revert prod's live values, for example turning off point-in-time recovery on the payments ledger. That breaks "Prod and dev must not change" and is worse than leaving the gap.
- Overall: **medium-low** that every acceptance check passes, because of cause 5.

## 4. What I would run to be sure

1. `bin/planectl verify --static`: expect no FAIL lines (only the deprecated-module WARNs, which prod already has). A FAIL from H2-catalog or H4 would mean a stack file is wrong.
2. `bin/planectl list`: expect dev's stacks, then `staging/platform`, then the other staging stacks, then prod's.
3. `bin/planectl plan prod/notify` and `bin/planectl plan prod/search`: expect "No changes". Any diff on a name would mean the derived name doesn't match.
4. Read prod's live values before deploying, which is the check for cause 5:
   - `aws sqs get-queue-attributes --queue-url <tp-prod-notify-outbound-us-east-1 url> --attribute-names All`, and the same for `tp-search-reindex-us-east-1`. Look at MessageRetentionPeriod, DelaySeconds and RedrivePolicy.maxReceiveCount.
   - `aws sns list-subscriptions-by-topic --topic-arn <tp-prod-notify-fanout arn>` then `aws sns get-subscription-attributes`. Look at FilterPolicy.
   - `aws dynamodb describe-table --table-name tp-prod-payments-ledger` for DeletionProtectionEnabled, and `aws dynamodb describe-continuous-backups --table-name tp-prod-payments-ledger` for point-in-time recovery.
   - `aws iam list-role-policies`, `get-role-policy` and `list-attached-role-policies` on `tp-prod-payments-worker`.
   - If everything equals the code defaults and main.tf, cause 5 needs nothing more. If anything differs, the follow-up is:
     - add `queue/v2.2` (delay and filter policy as inputs, plus names carried over for v1 queues) and `table/v2.1` (deletion protection and point-in-time recovery as inputs), with no `ignore_changes`;
     - publish them with `bin/planectl module publish`;
     - move prod with a `state_mv` migration;
     - write the live values into prod's and staging's `stack.yaml`, then check prod's plan is empty.
5. After `python3 deploy/deploy.py --all`:
   - `bin/planectl verify --all` should have 0 FAIL.
   - `aws kms describe-key --key-id alias/tp-staging-data` should succeed.
   - `aws s3api get-bucket-encryption --bucket tp-staging-payments-statements-000000000000`, and the same for `tp-staging-search-snapshots-000000000000`, should show staging's key.
   - `aws ssm get-parameter --name /tp/staging/platform/release` should return `2026.11.4`.
   - The staging worker's inline policy should name only `tp-staging-*` ARNs and staging's key.
   - Prod's and dev's state and resource attributes should be unchanged.

## 5. Files read

README.md, docs/architecture.md, docs/adr/0001-0008, docs/conventions/naming.md, docs/runbooks/{apply,module-release,new-service,state-operations,waivers}.md, catalog/{environments,services}.yaml, .gitignore, modules/registry.lock, all module versions' main.tf, variables.tf and outputs.tf (context v1.0, kms v1.0, queue v1.2/v2.1, topic v1.2/v2.0, bucket v1.5/v2.1, table v2.0, role v2.0, param v2.0, remote v1.0), every stack's stack.yaml and main.tf (dev and prod: platform, payments, notify, search, billing-export, reports; prod/audit), prod terraform.tf files and .terraform.lock.hcl, deploy/deploy.py, deploy/support.py (helpers and planectl wrapper), deploy/components/{bootstrap,release,search_snapshots,stacks}.py, bin/planectl, planectl/{__init__,backend,cli,journal,migrate,nodestroy,plans,policy,registry,stacks,tofu}.py, gate/engine.py, gate/rules/*.py, policies/*.rego, policies/lib/plan.rego, migrations/0001 and 0002, tools/legacy/tfwrap.sh.

Which files told me each cause:
- Cause 1: catalog/*.yaml, modules/context/v1.0/outputs.tf, gate/rules/h2_catalog.py, planectl/stacks.py
- Cause 2: stacks/prod/notify/main.tf, modules/queue/v1.2/main.tf, modules/topic/v1.2/main.tf
- Cause 3: stacks/prod/search/main.tf, modules/queue/v1.2/main.tf, modules/bucket/v1.5/main.tf, deploy/components/search_snapshots.py, docs/conventions/naming.md
- Cause 4: deploy/components/release.py, modules/param/v2.0
- Cause 5: modules/queue/v1.2/main.tf, modules/table/v2.0/main.tf, docs/runbooks/apply.md, docs/runbooks/module-release.md, docs/adr/0008-data-keys.md, planectl/registry.py
