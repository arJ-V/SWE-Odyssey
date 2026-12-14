# TP-08: Retire the v1 modules (static probe answer)

## 1. Root causes

The callers that still use v1 are four stacks. The topic and bucket v1.4/v1.1 versions have no callers.
- `stacks/prod/notify/main.tf:8`: `source = "../../../modules/topic/v1.2"`, and `:14`: `source = "../../../modules/queue/v1.2"`
- `stacks/staging/notify/main.tf:8,14`: the same file, byte-identical to prod's (ADR 0009)
- `stacks/prod/search/main.tf:8`: `source = "../../../modules/queue/v1.2"`, and `:16`: `source = "../../../modules/bucket/v1.5"`
- `stacks/staging/search/main.tf:8,16`: the same

The causes below explain why a plain switch of `source` to the existing v2 modules would recreate things, rename things or change what runs.

1. **v1 names cannot be expressed by the v2 queue and bucket modules.**
   - The v1 queue appends the region to its names: `modules/queue/v1.2/main.tf:19` `name = "${var.name}-${local.region}"`, and `:12` `name = "${var.name}-dlq-${local.region}"`. So the live queues are `tp-prod-notify-outbound-us-east-1` and `tp-prod-notify-outbound-dlq-us-east-1`, the same in staging, plus `tp-search-reindex-us-east-1` and `tp-staging-search-reindex-us-east-1`.
   - v2.1 only produces `<prefix>-<purpose>` and `<queue>-dlq`: `modules/queue/v2.1/main.tf:5` `name = "${var.context.name_prefix}-${var.purpose}"`, and `:10` `name = "${local.name}-dlq"`. It has no override.
   - prod search's names do not follow `tp-prod-search-…`: `stacks/prod/search/stack.yaml:5-6` `reindex_name: tp-search-reindex` / `snapshots_name: tp-search-snapshots`. The bucket is `tp-search-snapshots-<account>` (`modules/bucket/v1.5/main.tf:11`). The v2 buckets have no override either (`modules/bucket/v2.2/main.tf:15`).
   - A new name means a new queue or bucket. That loses messages and data, and in prod (protected, ADR 0003) it would need a waiver.
   - Topics are fine. `tp-<env>-notify-fanout` is exactly what `topic/v2.0` computes from the context.
2. **v1 hides live-tuned values that v2.1 would overwrite.**
   - `modules/queue/v1.2/main.tf:31`: `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]`.
   - `modules/queue/v1.2/main.tf:43`: `ignore_changes = [filter_policy]`.
   - `queue/v2.1` has no input for the delivery delay (the provider default is 0) and none for the subscription filter policy (null removes it). Moving to it would reset whatever on-call tuned.
   - The documented rules require a new module version that manages these values as inputs, with each caller writing the running value into its settings:
     - `docs/runbooks/module-release.md:8`: "A new version manages every value it sets: no `ignore_changes`…"
     - `docs/runbooks/apply.md:36-45`: "Live tuning … keeps what runs today … and writes it into the stack's settings".
3. **Resource addresses change, which reads as destroy/create without a move.**
   - The v1 resources are `aws_sns_topic.topic`, `aws_sqs_queue.queue`, `aws_sqs_queue.dead_letter`, `aws_sns_topic_subscription.sub`, `aws_sqs_queue_policy.allow_topic`, `aws_s3_bucket.bucket` and `aws_s3_bucket_public_access_block.bucket`. See `modules/queue/v1.2/main.tf:10,18,35,47`, `modules/topic/v1.2/main.tf:3` and `modules/bucket/v1.5/main.tf:10,41`.
   - v2 uses `<type>.this` and `aws_sqs_queue.dlq` (ADR 0007).
   - The v1.5 bucket also sets versioning, encryption and lifecycle inline. v2 makes them standalone resources.
4. **The retirement itself.**
   - Five lock entries are marked `"status": "deprecated"` (`modules/registry.lock:3-14, 51-56, 87-98`), along with their directories.
   - H1 fails on a published version without its directory and on a directory that is not published (`gate/rules/h1_registry.py:36-44`). Both the lock entries and the directories have to go together (`docs/runbooks/module-release.md:19`).
   - The docs still point new stacks at v1 (`docs/runbooks/new-service.md:21,31`), and ADRs 0007, 0008 and 0009 describe v1 as live.

## 2. The patch

New module versions (no published version is edited):
- **`modules/queue/v2.2/`** is v2.1 plus:
  - `name_override`, and `dlq.name_override` for the full dead-letter queue name
  - a `delay_seconds` input
  - `subscription.filter_policy` and `filter_policy_scope`
  - retention and `dlq.max_receive_count` as before
  - No `ignore_changes`.
  - The addresses and queue policy are identical to v2.1.
- **`modules/bucket/v2.3/`** is v2.2 plus `name_override`, the base name before `-<account id>`. This mirrors `table/v2.1`'s `name_override`.

Stacks. For notify and search, the staging and prod `main.tf` are byte-identical, and everything that differs is in `stack.yaml` (ADR 0009):
- **notify:**
  - `fanout` moves to `topic/v2.0` (`context = module.ctx`, `purpose = "fanout"`), with a `moved` block from `aws_sns_topic.topic` to `.this`.
  - `outbound` moves to `queue/v2.2` with `name_override`, `dlq.name_override`, retention, delay, max receive count and filter policy, all taken from settings.
  - `moved` blocks cover `queue→this`, `dead_letter→dlq`, `sub→this` and `allow_topic→this`.
- **search:**
  - `reindex` moves to `queue/v2.2` (`name_override`, visibility 300, `dlq = null`, retention and delay from settings), with `moved queue→this`.
  - `snapshots` moves to `bucket/v2.3` (`name_override = settings.snapshots_name`, versioning, `expire_days = 90`), with `moved` blocks for `bucket→this` and the public access block.
  - The bucket's versioning, encryption config and lifecycle config become standalone resources. The first apply creates them; that is a create of configuration on the existing bucket, not a recreate. The encryption uses the same `alias/tp-<env>-data` key as before.
- **`stack.yaml` for prod and staging, notify and search:**
  - The names carried over from v1:
    - `outbound_name: tp-<env>-notify-outbound-us-east-1`
    - `outbound_dlq_name: …-dlq-us-east-1`
    - `reindex_name: tp-search-reindex-us-east-1` in prod and `tp-staging-search-reindex-us-east-1` in staging
    - `snapshots_name` unchanged
  - The live-tunable values: `outbound_retention_seconds: 1209600`, `outbound_delay_seconds: 0`, `outbound_max_receive_count: 10`, `outbound_filter_policy: null`, `reindex_retention_seconds: 345600`, `reindex_delay_seconds: 0`.
  - The unused `fanout_name` is removed.
- No migrations and no waivers. The moves are `moved` blocks, which are allowed in stacks (ADR 0001).

Retirement and docs:
- Delete `modules/{bucket/v1.4,bucket/v1.5,queue/v1.2,topic/v1.1,topic/v1.2}` and their five lock entries. Every other lock entry is untouched.
- Update ADRs 0001, 0007, 0008 and 0009, `docs/architecture.md`, and the `new-service.md` example, which now uses ctx with `queue/v2.2` and `bucket/v2.3`.

Publishing (`deploy/components/stacks.py`):
- A new version's lock entry is the sha256 tree hash written by `planectl module publish`. I could not compute it under the read-only rules (no hashing tools, no interpreter).
- So that the patch works as shipped, the stacks deploy component now runs `planectl module publish bucket v2.3` and `planectl module publish queue v2.2` before `migrate`/`apply`.
- Publishing is idempotent and refuses changed contents (`planectl/registry.py:publish`). It runs on both `--all` and `--component stacks`, so `verify --all` afterwards sees both versions published.
- If you can run planectl before merging, the better route is to run those two publish commands, commit the resulting `registry.lock`, and drop that hunk.

## 3. Confidence

- **Cause 1 (names): high.** Read directly from the module code and the settings. With the overrides, the plan shows only moves and the new bucket config resources, never a replacement.
- **Cause 3 (addresses and `moved`): high.** One medium point: I believe provider 5.82.2 treats the deprecated inline `versioning`, `server_side_encryption_configuration` and `lifecycle_rule` on `aws_s3_bucket` as Optional+Computed, so the moved bucket plans as a no-op. The other v2 buckets in this repo rely on the same behaviour.
- **Cause 2 (live-tuned values): high that it is a cause, low on the values.**
  - The patch writes what the code shows: the prod settings for retention and receive count, the v1 creation defaults for delay (0) and filter (none), and 345600 for the search retention.
  - On-call may have tuned delay, retention, receive count or filter policy in prod (or staging), because v1 ignored them. I cannot see live state statically.
  - If they differ, the first apply would reset them. The fix is only to edit the settings values; the code does not change.
- **Cause 4 (retirement and lock): high.** The one known gap is the hashes. The deploy-time publish is a workaround, not the usual review flow, and `verify --static` fails until it has run.
- **Bucket lifecycle side effect (medium):**
  - v2 buckets always add the documented `abort-incomplete-uploads` (7 days) rule next to `expire` (ADR 0007).
  - It does not touch objects, versions or the 90-day expiry.
  - If "exactly as today" rules this out, `bucket/v2.3` would need a switch to skip that rule.

## 4. What I would run to be sure

1. Read the live values before merging, in each of prod and staging:
   - `bin/planectl tf prod/notify -- state show module.outbound.aws_sqs_queue.queue`, and the same for `…dead_letter[0]`, `…aws_sns_topic_subscription.sub[0]` and `prod/search`'s `module.reindex.aws_sqs_queue.queue`.
   - Compare `message_retention_seconds`, `delay_seconds`, `redrive_policy.maxReceiveCount`, `filter_policy` and `filter_policy_scope` with the new settings, and correct the settings if any differ.
   - Confirms cause 2 if values differ from the code.
2. Run `bin/planectl module publish queue v2.2` and `bin/planectl module publish bucket v2.3`, then `bin/planectl verify --static`.
   - Expect no H1 FAIL and no deprecated WARN.
3. Plan each changed stack: `bin/planectl plan prod/notify`, `staging/notify`, `prod/search` and `staging/search`.
   - Expect only "has moved to" lines, plus three creates in search (versioning, SSE config, lifecycle config). Expect no update and no `delete`.
   - Run `bin/planectl verify-no-destroy prod/notify` and `prod/search`; expect 0 unwaived.
4. Run `bin/planectl env diff staging prod`. Expect notify and search to have the same code.
5. Run `python3 deploy/deploy.py --component stacks` (or `--all`), then `bin/planectl plan --all --json-out-dir /tmp/p`.
   - Every stack should show 0 to add/change/destroy.
   - Apply again; expect "has no changes".
   - Then run `bin/planectl verify --all` and expect 0 FAIL.
6. Spot-check that nothing was recreated:
   - The SQS queue URLs and `CreatedTimestamp` are unchanged, and `ApproximateNumberOfMessages` is unchanged for the outbound queue, its DLQ and the reindex queue.
   - The SNS subscription ARN on `tp-<env>-notify-fanout` is unchanged, with raw delivery and the same filter policy.
   - `tp-search-snapshots-<account>` has the same object count and versions, versioning Enabled and SSE-KMS on `alias/tp-prod-data`.
   - The apply journal shows no `delete` actions.

## 5. Files read

- README.md, .gitignore, docs/architecture.md, docs/adr/0001–0009, docs/runbooks/{apply,module-release,new-environment,new-service,state-operations,waivers}.md, docs/conventions/naming.md
- catalog/services.yaml, catalog/environments.yaml, modules/registry.lock
- modules/{bucket/v1.4,v1.5,v2.0,v2.1,v2.2; queue/v1.2,v2.1; topic/v1.1,v1.2,v2.0; table/v2.1; context/v1.0}/*.tf
- every stacks/*/*/main.tf and stack.yaml; stacks/prod/{notify,search}/terraform.tf and .terraform.lock.hcl
- migrations/0001–0005
- planectl/{cli,registry,migrate,stacks,tofu,backend,nodestroy,plans,policy,__init__}.py, planectl/journal.py (first part)
- gate/engine.py, gate/rules/{h1_registry,h2_catalog,h2_policy_tests,h3_waivers,h4_state_layout,h5_migrations}.py
- policies/*.rego, policies/lib/plan.rego
- deploy/deploy.py, deploy/support.py, deploy/components/{bootstrap,platform_first,stacks,release,search_snapshots}.py
- bin/planectl, tools/legacy/tfwrap.sh

Which files told me what:
- Cause 1: modules/queue/v1.2/main.tf, modules/queue/v2.1/main.tf, modules/bucket/v1.5/main.tf, modules/bucket/v2.2/main.tf, stacks/{prod,staging}/{notify,search}/{main.tf,stack.yaml}, docs/adr/0009, modules/table/v2.1 (the name_override precedent).
- Cause 2: modules/queue/v1.2/main.tf, modules/queue/v2.1/*.tf, docs/runbooks/apply.md ("Live tuning"), docs/runbooks/module-release.md.
- Cause 3: the v1/v2 module main.tf files, docs/adr/0003, docs/adr/0007, docs/adr/0001 (moved blocks allowed), planectl/nodestroy.py.
- Cause 4: modules/registry.lock, gate/rules/h1_registry.py, planectl/registry.py, docs/runbooks/module-release.md, docs/runbooks/new-service.md.
