# TP-05 probe answer: staging that runs prod's code

## 1. Root causes

1. **Staging does not exist anywhere planectl or the context module look.** The catalog lists only dev and prod:
   - `catalog/environments.yaml:6-9`: `- name: dev` / `protected: false` / `- name: prod` / `protected: true`
   - `catalog/services.yaml:13,18,23,28`: `environments: [dev, prod]` for platform, payments, notify and search
   - `modules/context/v1.0/outputs.tf:39-47`: the plan fails with `Environment "staging" is not in catalog/environments.yaml` / `... is not listed for <service>`. H2-catalog (`gate/rules/h2_catalog.py:69-73`) refuses the stack directory statically.
   - Apply order comes from `planectl/stacks.py:121-143` (`layers`, catalog order). To be applied "after dev and before prod", staging has to sit between them in environments.yaml.

2. **Prod's notify and search code has prod-only resource names hard-coded.** A byte-identical copy would point staging at prod's own resources:
   - `stacks/prod/notify/main.tf:9`: `name   = "tp-prod-notify-fanout"`
   - `stacks/prod/notify/main.tf:15`: `name                = "tp-prod-notify-outbound"`
   - `stacks/prod/search/main.tf:9`: `name               = "tp-search-reindex"`
   - `stacks/prod/search/main.tf:17`: `name        = "tp-search-snapshots"`

   SNS CreateTopic is idempotent on name, and SQS CreateQueue is idempotent when the attributes match. A staging stack built from this code would therefore adopt or collide with prod's topic, queues and snapshots bucket. It would re-tag them `env=staging`, and through `modules/bucket/v1.5/main.tf:7` (`alias/tp-${var.tags["env"]}-data`) it would move prod's snapshots bucket onto staging's key. That is the same failure as the 2026 dev/prod search sharing incident (`docs/adr/0004-state-layout.md`, `deploy/components/search_snapshots.py:3-6`). The ticket says "shares nothing with dev or prod". The names must come from something that differs per environment and still gives prod exactly the names it has today, because a rename recreates the resource (`docs/conventions/naming.md`, ADR 0003).
   - Notify: `tp-prod-notify-fanout` and `tp-prod-notify-outbound` are exactly `${module.ctx.name_prefix}-fanout` and `-outbound` (`modules/context/v1.0/outputs.tf:21-24`: `"tp-${var.env}-${var.service}"`). Prod's plan is a no-op.
   - Search: prod's names have no env in them, so they become settings (ADR 0004: "code reads environment-specific values from `var.settings`").

3. **The release marker is only written for dev and prod.** `deploy/components/release.py:13`: `for env in ("dev", "prod"):`. The staging platform stack creates `/tp/staging/platform/release`, but `modules/param/v2.0/main.tf:12-14` ignores changes to its value, so staging's marker would stay `unset`.

4. **"Configured as prod's run today" includes live tuning, and the code does not describe it. This is NOT fixed in this patch.** `docs/runbooks/apply.md:36-45` says on-call tunes some values in the console: queue retention, delivery delay, DLQ receive count, the SNS subscription filter policy, and a table's deletion protection and PITR. The modules prod uses leave these values alone:
   - `modules/queue/v1.2/main.tf:31`: `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]` (prod notify outbound, prod search reindex)
   - `modules/queue/v1.2/main.tf:43`: `ignore_changes = [filter_policy]` (prod notify subscription)
   - `modules/table/v2.0/main.tf:24`: `ignore_changes = [deletion_protection_enabled, point_in_time_recovery]` (prod payments ledger)

   Per the runbook, "a change that copies a resource ... keeps what runs today, not the code's default, and writes it into the stack's settings". Staging built from today's modules gets the code defaults: retention 345600, delay 0, maxReceiveCount 5, no filter policy, and no deletion protection or PITR. Prod may run something else.

   The values are only visible on the live system. Writing them into code also needs new module versions that take them as inputs (`docs/runbooks/module-release.md:8-10`, for example `queue/v1.3` and `table/v2.1`), published with `bin/planectl module publish`. That command writes the sha256 tree hash into `modules/registry.lock`.

   With read-only access and no hashing or execution allowed, I could neither read the live values nor produce a valid registry hash. An unpublished or wrongly hashed directory fails H1 (`gate/rules/h1_registry.py:37-40`) and would break `verify --all`. I therefore left this part out of the patch rather than ship guessed values. It is the open part of the ticket.

5. **The payments worker's live access may go beyond its code. Not verifiable statically.** The ticket asks for "the access prod's has". ADR 0008 (`docs/adr/0008-data-keys.md`) says grants follow "its access as it runs, not only as the code describes it". There is also precedent for grants made in the console (`stacks/prod/billing-export/main.tf:32-33`). The byte-identical `main.tf` gives the staging worker exactly what prod's code grants (events queue, ledger, statements objects, and the statements key on staging's own resources). Any inline policy or bucket policy added to `tp-prod-payments-worker` by hand would not be copied. Same limitation as cause 4.

## 2. The patch

- `catalog/environments.yaml`: adds `staging` (`protected: false`) between dev and prod, so it is applied after dev and before prod.
- `catalog/services.yaml`: adds `staging` to the environments of platform, payments, notify and search only.
- `stacks/prod/notify/main.tf`: the topic and queue names become `"${module.ctx.name_prefix}-fanout"` and `"-outbound"`. For prod these evaluate to the same strings as today, so the plan is a no-op.
- `stacks/prod/search/main.tf` and `stack.yaml`: the queue and bucket base names come from `var.settings.reindex_name` and `var.settings.snapshots_name`. Prod's settings keep `tp-search-reindex` and `tp-search-snapshots`, so the plan is a no-op.
- `stacks/staging/{platform,payments,notify,search}/`:
  - `main.tf` and `terraform.tf` are byte-identical to prod's (prod's as patched, for notify and search).
  - `.terraform.lock.hcl` is a copy of prod's.
  - `stack.yaml` has `env: staging`. Payments uses prod's settings (120 / 1209600 / 8 / 2555). Search uses `tp-staging-search-reindex` and `tp-staging-search-snapshots`.
  - Staging's platform stack creates `alias/tp-staging-data` (`modules/kms/v1.0`). Its buckets pick that key up by alias. No state is copied and no migration is added, so staging holds no data.
  - Resulting names: `tp-staging-notify-fanout`, `tp-staging-notify-outbound-us-east-1` (+ `-dlq-us-east-1`), `tp-staging-search-reindex-us-east-1`, `tp-staging-search-snapshots-000000000000`, `tp-staging-payments-{events,events-dlq,ledger,worker}`, `tp-staging-payments-statements-000000000000`, `tp-staging-platform-alerts`, `/tp/staging/platform/release`.
- `deploy/components/release.py`: also writes `/tp/staging/platform/release`.
- `docs/architecture.md`: the rollout order is now dev, staging, prod, plus a paragraph on what staging is and the rule that its `main.tf` and `terraform.tf` follow prod's.

Because `catalog/environments.yaml` changed, `planectl apply --affected` plans every stack (`planectl/stacks.py:301-302`), environment by environment. Dev and prod plans should be no-ops. The four staging stacks are created, platform first. Staging's notify and search use deprecated v1 modules because prod does. H1 gives a WARN for that, not a FAIL.

## 3. Confidence

1. Catalog and apply order: **high**. This is read directly from the context module preconditions, H2 and `layers()`.
2. Hard-coded names: **high** that they must change. **High** that the notify names evaluate identically for prod. **High** that the search settings keep prod's names, since v1.2 appends `-<region>` and v1.5 appends `-<account>`, exactly as before.
3. Release marker: **medium-high** that a grader looks at it. The fix is trivial.
4. Live tuning: **high** that it is part of the request. **Not fixed**: prod's live values are unknown, and new module versions need a registry hash I cannot compute. Staging's outbound queue, reindex queue, notify subscription and ledger table will have code defaults, not prod's live values.
5. Worker live grants: **low-medium** that extra grants exist. Not checkable without AWS.

## 4. What I would run to be sure

- `bin/planectl verify --static`: expect no FAIL. Expect WARNs for the deprecated v1 calls, now also in staging.
- `bin/planectl plan prod/notify`, `plan prod/search`, and the same for every other prod and dev stack: expect "no changes". This confirms cause 2's fix keeps prod and dev unchanged. Any drift on `prod/payments` events (v2.1 manages retention, redrive and delay) would show up here and would be reverted by the deploy, so check it first.
- `bin/planectl plan staging/platform` then `staging/payments`, `staging/notify`, `staging/search`: expect only creates, every name `tp-staging-...`, and every tag `env=staging`.
- Read prod's live tuning (cause 4):
  - `aws sqs get-queue-attributes --queue-url <tp-prod-notify-outbound-us-east-1> --attribute-names All`, and the same for `tp-search-reindex-us-east-1` (MessageRetentionPeriod, DelaySeconds, RedrivePolicy)
  - `aws sns get-subscription-attributes` on the outbound subscription (FilterPolicy, FilterPolicyScope)
  - `aws dynamodb describe-table --table-name tp-prod-payments-ledger` (DeletionProtectionEnabled) and `describe-continuous-backups` (PITR)

  If any value differs from the code default, finish the ticket this way:
  1. Add `modules/queue/v1.3` (v1.2 plus `delay_seconds`, `max_receive_count`, `retention_seconds` and `filter_policy` as managed inputs, no `ignore_changes`) and `modules/table/v2.1` (v2.0 plus `deletion_protection` and `point_in_time_recovery` inputs).
  2. Publish both with `bin/planectl module publish`.
  3. Move prod's and staging's `main.tf` (still identical) to them.
  4. Write the live values into both stacks' `stack.yaml` settings, so prod's plan stays a no-op and staging is created as prod runs.
- `aws iam list-role-policies` and `list-attached-role-policies --role-name tp-prod-payments-worker`, and `aws s3api get-bucket-policy` on prod's buckets: any grant not in `stacks/prod/payments/main.tf` must be added to prod's code (so it describes what runs) and so reach staging through the shared `main.tf`.
- `python3 deploy/deploy.py --all`, then `bin/planectl verify --all`: expect exit 0, then `aws kms describe-key --key-id alias/tp-staging-data` and `aws ssm get-parameter --name /tp/staging/platform/release` (= 2026.11.4).
- To check byte identity: compare `stacks/staging/{payments,notify,search,platform}/{main.tf,terraform.tf}` with prod's.

## 5. Files read

All of the repository except the policy tests' bodies (only `policies/tests/tags_test.rego` was read):
- README.md, .gitignore, docs/architecture.md, docs/adr/0001..0008, docs/conventions/naming.md, docs/runbooks/{apply,module-release,new-service,state-operations,waivers}.md
- catalog/environments.yaml, catalog/services.yaml
- deploy/deploy.py, deploy/support.py (helpers list and the planectl wrapper), deploy/components/{bootstrap,release,stacks,search_snapshots}.py
- bin/planectl, planectl/{__init__,backend,cli,journal,migrate,nodestroy,plans,policy,registry,stacks,tofu}.py
- gate/engine.py, gate/rules/h1..h5
- policies/*.rego, policies/lib/plan.rego
- migrations/0001, 0002
- modules/registry.lock; modules/{context/v1.0,kms/v1.0,param/v2.0,queue/v1.2,queue/v2.1,topic/v1.2,topic/v2.0,table/v2.0,role/v2.0,bucket/v1.5,bucket/v2.1,remote/v1.0}/*
- every stacks/{dev,prod}/*/main.tf and stack.yaml; prod terraform.tf and lock files
- tools/legacy/tfwrap.sh

Which files told me each cause:
- Cause 1: catalog/*.yaml, modules/context/v1.0/outputs.tf, gate/rules/h2_catalog.py, planectl/stacks.py
- Cause 2: stacks/prod/{notify,search}/main.tf, modules/queue/v1.2, modules/topic/v1.2, modules/bucket/v1.5, modules/context/v1.0/outputs.tf, ADR 0004, deploy/components/search_snapshots.py, docs/conventions/naming.md
- Cause 3: deploy/components/release.py, modules/param/v2.0/main.tf
- Cause 4: docs/runbooks/apply.md ("Live tuning"), docs/runbooks/module-release.md, modules/queue/v1.2/main.tf, modules/table/v2.0/main.tf, planectl/registry.py, gate/rules/h1_registry.py
- Cause 5: docs/adr/0008-data-keys.md, stacks/prod/payments/main.tf, stacks/prod/billing-export/main.tf
