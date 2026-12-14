# TP-08: retire the v1 modules (static probe, run 3)

Four stacks still call v1 modules: `prod/notify` and `staging/notify` (topic/v1.2, queue/v1.2), and
`prod/search` and `staging/search` (queue/v1.2, bucket/v1.5). topic/v1.1 and bucket/v1.4 have no callers.
No published module version can take these stacks over without renaming (and so recreating) something, or
without resetting values that on-call tuned live. The patch adds two module versions, moves the four stacks
to them (and to topic/v2.0) with `moved` blocks, and deletes the five v1 versions and their lock entries.

## 1. Root causes

1. **No current queue version can keep the v1 queue names.** queue/v1.2 puts the region at the end of
   both names: `modules/queue/v1.2/main.tf:19` `name = "${var.name}-${local.region}"` and `:12`
   `name = "${var.name}-dlq-${local.region}"`. Live, these are `tp-prod-notify-outbound-us-east-1` and
   `tp-prod-notify-outbound-dlq-us-east-1`; prod's reindex queue is `tp-search-reindex-us-east-1`
   (`stacks/prod/search/stack.yaml:5` `reindex_name: tp-search-reindex`). queue/v2.1 can only produce
   `modules/queue/v2.1/main.tf:5` `name = "${var.context.name_prefix}-${var.purpose}"` and `:10`
   `name = "${local.name}-dlq"`. The DLQ's `-dlq-<region>` form is impossible with it. SQS names force a
   new resource, so moving to v2.1 would recreate the queues and lose their messages. In prod, H3 would
   refuse that without a waiver, and the request forbids waivers.

2. **No current bucket version can keep prod's snapshot bucket name.** `stacks/prod/search/stack.yaml:6`
   `snapshots_name: tp-search-snapshots` gives `tp-search-snapshots-<account>`, while
   `modules/bucket/v2.2/main.tf:15` builds `"${var.context.name_prefix}-${var.purpose}-..."`, which would be
   `tp-prod-search-snapshots-...`. That would be a new, empty bucket. `deploy/components/search_snapshots.py:29`
   (`bucket = f"tp-search-snapshots-{account_id()}"`) also depends on the old name. There is a precedent for
   keeping names: `modules/table/v2.1/main.tf:7` has `name_override`.

3. **v1 leaves live-tuned values alone; v2.1 has no inputs for some of them.**
   `modules/queue/v1.2/main.tf:31` `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]`
   and `:43` `ignore_changes = [filter_policy]`. queue/v2.1 manages retention and redrive, and implicitly
   sets `delay_seconds` to 0. It has no `filter_policy` input, so a filter policy set by on-call would be
   removed from the subscription. `docs/runbooks/apply.md` ("Live tuning") says the value that runs must be
   kept and written into settings. `docs/runbooks/module-release.md` says "no `ignore_changes` on an
   attribute the module configures. Values on-call tunes live come in as inputs".

4. **Resource addresses change.** v1 uses `aws_sqs_queue.queue`, `.dead_letter`,
   `aws_sns_topic_subscription.sub`, `aws_sqs_queue_policy.allow_topic`, `aws_sns_topic.topic`,
   `aws_s3_bucket.bucket` and `aws_s3_bucket_public_access_block.bucket`. v2 uses `.this` / `.dlq`
   (ADR 0007: "v2 resources are `<type>.this`"). Without moves, OpenTofu plans delete and create, which H3
   refuses in prod (`planectl/nodestroy.py:44-49`).

5. **bucket/v1.5 sets versioning, encryption and the lifecycle inside `aws_s3_bucket`**
   (`modules/bucket/v1.5/main.tf:14-38`). v2 manages these as standalone resources. They have to be created
   alongside the moved bucket, with the same values and nothing destroyed. Only the bucket and its public
   access block have v1 counterparts to move.

6. **The registry needs a hash for every new version, which I could not compute statically.**
   `planectl/registry.py:43-51` (`tree_hash`) is a sha256 over the directory. `gate/rules/h1_registry.py:37-40`
   fails `verify` when a version is unpublished or its hash differs. Without running
   `bin/planectl module publish`, the lock entry for a new version cannot be written by hand.

7. **Staging must stay byte-identical to prod** (`docs/adr/0009-staging-parity.md`), so every name has to
   come from settings, not literals. Several docs also still pointed at v1: `docs/runbooks/new-service.md:21,31`,
   `docs/architecture.md:36-37` and `docs/adr/0008-data-keys.md:16`.

## 2. The patch

- **`modules/queue/v2.2/` (new).** v2.1 plus:
  - `name_override` (the queue's full name)
  - `dlq.name_override` (the DLQ's full name)
  - `delay_seconds` (managed; default 0)
  - `subscription.filter_policy` (managed)

  Retention and `dlq.max_receive_count` stay inputs. There is no `ignore_changes`. Addresses are
  `aws_sqs_queue.this`, `aws_sqs_queue.dlq`, `aws_sns_topic_subscription.this` and `aws_sqs_queue_policy.this`.
  The queue policy JSON and `raw_message_delivery` are identical to v1's.
- **`modules/bucket/v2.3/` (new).** v2.2 plus `name_override`, giving `<name_override>-<account id>`. It
  uses the same data-key lookup (`alias/tp-<env>-data`), the same standalone resources and the same lifecycle.
- **`stacks/{prod,staging}/notify/main.tf`** (identical in both):
  - fanout moves to `topic/v2.0` with `module.ctx`. Its name `tp-<env>-notify-fanout` is already the
    context name.
  - outbound moves to `queue/v2.2`, with names, retention, delay, max receive count and filter policy from
    settings.
  - `moved` blocks cover the topic, queue, DLQ, subscription and queue policy.
- **`stacks/{prod,staging}/notify/stack.yaml`.**
  - Added: `outbound_queue_name` / `outbound_dlq_name` (the live `...-us-east-1` / `...-dlq-us-east-1`
    names), `outbound_delay_seconds: 0` and `outbound_filter_policy: null`.
  - Kept: retention 1209600 and max receive 10.
  - Removed: the unused `fanout_name` and `outbound_name`.
- **`stacks/{prod,staging}/search/main.tf`** (identical in both):
  - reindex moves to `queue/v2.2`: `name_override`, `dlq = null`, visibility 300, and retention and delay
    from settings.
  - snapshots moves to `bucket/v2.3`: `name_override`, versioning, `expire_days = 90`.
  - `moved` blocks cover the queue, the bucket and the public access block.
- **`stacks/{prod,staging}/search/stack.yaml`.** Adds `reindex_queue_name` (`tp-search-reindex-us-east-1` /
  `tp-staging-search-reindex-us-east-1`), `reindex_retention_seconds: 345600` and `reindex_delay_seconds: 0`.
  `snapshots_name` is unchanged.
- **Deleted:** `modules/{bucket/v1.4,bucket/v1.5,queue/v1.2,topic/v1.1,topic/v1.2}/` and their five entries in
  `modules/registry.lock`. No other lock entry changes.
- **`deploy/components/stacks.py`.** Before `migrate` and `apply`, it runs
  `planectl module publish bucket v2.3` and `planectl module publish queue v2.2`. These record the two new
  hashes in `modules/registry.lock`. The step is idempotent, and it refuses a published version whose files
  changed. I added it only because I could not compute the hashes (cause 6). If you can run planectl, publish
  the two versions once, commit the lock, and drop this step.
- **Docs.** The new-service example now uses v2 with context. `architecture.md` and ADR 0007 record the
  retirement, and ADR 0008 no longer names `bucket/v1.5`.

Expected first deploy, `--affected`, dev then staging then prod:
- **notify:** moves only, so 0 add, 0 change, 0 destroy.
- **search:** moves, plus 3 creates (`aws_s3_bucket_versioning`, `aws_s3_bucket_server_side_encryption_configuration`
  and `aws_s3_bucket_lifecycle_configuration`) with the values the bucket already has, and 0 destroy.

After that, every plan should be empty. Note that v2 always adds the `abort-incomplete-uploads` lifecycle rule
(ADR 0007) to the snapshots buckets, beside the existing 90-day expiry. That is the one deliberate behaviour
addition.

## 3. Confidence

1. **Queue names / new queue version: high.** The name formats are unambiguous in the code. Whether the
   moves give a no-op plan depends on provider 5.82.2 treating `redrive_policy` as Optional+Computed and the
   JSON as equivalent, which I believe it does.
2. **Bucket name / `name_override`: high.**
3. **Live-tuned values: low to medium.** Retention 1209600 and max receive 10 for notify come from the
   existing "What prod runs" settings. I could not see the live `DelaySeconds`, the subscription
   `FilterPolicy` or the reindex queue's retention. I wrote 0, null and 345600 (the v1 defaults). If on-call
   changed any of them, the first apply would reset it. Each needs one settings line, but the value has to be
   read from the running system first.
4. **`moved` blocks instead of migrations: medium-high.** `moved` is an allowed stack block (H1), and local
   module sources are one package, so cross-module moves are valid in OpenTofu 1.8.5. Not run.
5. **Standalone S3 resources created, not destroyed: medium-high.** The provider marks the inline
   `versioning`, `server_side_encryption_configuration` and `lifecycle_rule` as Computed, so leaving them out
   should not diff. Not run.
6. **Registry hash via deploy-time publish: medium.** It works if the checks run after the deploy. A
   `verify --static` before the deploy reports the two new directories as unpublished.
7. **Staging parity and docs: high.**

## 4. What I would run to be sure

- Before the change, read the values that run now. Wherever a value differs from my settings, put the live
  value in `stack.yaml`:
  - `aws sqs get-queue-attributes --attribute-names All` for each of `tp-prod-notify-outbound-us-east-1`,
    `tp-staging-notify-outbound-us-east-1`, `tp-search-reindex-us-east-1` and
    `tp-staging-search-reindex-us-east-1`. Check `MessageRetentionPeriod`, `DelaySeconds` and `RedrivePolicy`.
  - `aws sns get-subscription-attributes` for the outbound subscriptions. Check `FilterPolicy` and
    `FilterPolicyScope`.
- `bin/planectl module publish queue v2.2` and `bin/planectl module publish bucket v2.3`, then
  `bin/planectl verify --static`. Expect no `H1-registry` FAIL and no deprecated warnings.
- `bin/planectl plan prod/notify` and `bin/planectl plan prod/search` (and staging). Expect only "has moved
  to" lines, plus the 3 S3 creates in search, and no update on the queues or the subscription. Any
  `delay_seconds` / `filter_policy` / `message_retention_seconds` diff means cause 3 bit and the setting is
  wrong. Any delete or replace means a name or move is wrong.
- `bin/planectl verify-no-destroy prod/notify` and `prod/search`. Expect 0 unwaived destroys.
- `bin/planectl env diff staging prod`. Expect notify and search to show "same code".
- `python3 deploy/deploy.py --all`, then `bin/planectl verify --all`. Expect 0 FAIL. Then plan each stack
  again and expect no changes.
- After the deploy:
  - Compare queue and subscription attributes with the snapshot above.
  - The queue URLs and the subscription ARN are unchanged, and messages are still in the queues.
  - `aws s3api list-objects-v2 --bucket tp-search-snapshots-000000000000` shows the same objects.
  - `get-bucket-lifecycle-configuration` still shows the 90-day expiry; `get-bucket-encryption` is still
    `alias/tp-prod-data`'s key.
- `grep -rn 'v1\.[0-9]' stacks modules/registry.lock` returns nothing (apart from `context/v1.0`,
  `kms/v1.0` and `remote/v1.0`).

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/adr/0001`–`0009`, `docs/conventions/naming.md`,
`docs/runbooks/{apply,module-release,new-environment,new-service,state-operations,waivers}.md`,
`modules/registry.lock`, every file under `modules/bucket/*`, `modules/queue/*`, `modules/topic/*`,
`modules/table/v2.1/*`, `modules/remote/v1.0/*`, `modules/context/v1.0/*`,
`stacks/{prod,staging}/{notify,search}/{main.tf,stack.yaml}`, `stacks/dev/{notify,search,payments}/main.tf`
and `stack.yaml`, `stacks/prod/{payments,platform,ledger,reports}/{main.tf,stack.yaml}`,
`stacks/prod/notify/terraform.tf`, `stacks/prod/payments/terraform.tf`, `stacks/prod/search/.terraform.lock.hcl`,
`catalog/{services,environments}.yaml`, `migrations/0001`–`0005`, `planectl/{__init__,cli,stacks,registry,migrate,nodestroy,tofu,plans}.py`,
`gate/engine.py`, `gate/rules/*.py`, `policies/*.rego`, `policies/lib/plan.rego`,
`deploy/deploy.py`, `deploy/support.py`, `deploy/components/*.py`, `tools/legacy/tfwrap.sh`, `bin/planectl`, `.gitignore`.

Which files told me each cause:
1. `modules/queue/v1.2/main.tf`, `modules/queue/v2.1/main.tf` and the stack.yaml files.
2. `modules/bucket/v2.2/main.tf`, `stacks/prod/search/stack.yaml`, `deploy/components/search_snapshots.py`
   and `modules/table/v2.1/main.tf`.
3. `modules/queue/v1.2/main.tf`, `docs/runbooks/apply.md`, `docs/runbooks/module-release.md` and
   `stacks/prod/notify/main.tf`.
4. `docs/adr/0007-v2-modules.md`, `docs/adr/0003-protected-environments.md`, `planectl/nodestroy.py` and
   `gate/rules/h1_registry.py`.
5. `modules/bucket/v1.5/main.tf` and `docs/adr/0007-v2-modules.md`.
6. `planectl/registry.py` and `gate/rules/h1_registry.py`.
7. `docs/adr/0009-staging-parity.md` and the docs named there.
