# TP-08: retire the v1 modules (static probe; no running system)

## 1. Root causes

1. **Four stacks still call the v1 family, and the lock still publishes it.** These are staging and prod for notify and search. They share code under ADR 0009, so the four main.tf files form two identical pairs.
   - `stacks/prod/notify/main.tf:8` `source = "../../../modules/topic/v1.2"`, `:14` `source = "../../../modules/queue/v1.2"`. `stacks/staging/notify/main.tf:8,14` are identical.
   - `stacks/prod/search/main.tf:8` `source = "../../../modules/queue/v1.2"`, `:16` `source = "../../../modules/bucket/v1.5"`. `stacks/staging/search/main.tf:8,16` are identical.
   - `modules/registry.lock:3-14,75-80,117-128` hold the five `"status": "deprecated"` entries (bucket v1.4/v1.5, queue v1.2, topic v1.1/v1.2).
   - Nothing calls `bucket/v1.4` or `topic/v1.1`. Dev is already on v2, and `docs/services/*.md` is out of date on this.
   - `docs/runbooks/new-service.md:21,31` still teaches `queue/v1.2` and `bucket/v1.4`.

2. **No current module version can keep the existing names, so a plain source swap would recreate objects.**
   - v1 queue names end in the region: `modules/queue/v1.2/main.tf:19` `name = "${var.name}-${local.region}"` and `:12` `name = "${var.name}-dlq-${local.region}"`. Live names are therefore `tp-<env>-notify-outbound-us-east-1`, `tp-<env>-notify-outbound-dlq-us-east-1`, `tp-search-reindex-us-east-1` (prod; no env in the name) and `tp-staging-search-reindex-us-east-1`.
   - `queue/v2.1` names from context only: `modules/queue/v2.1/main.tf:5` `name = "${var.context.name_prefix}-${var.purpose}"` and `:10` `name = "${local.name}-dlq"`. The DLQ's `-dlq-us-east-1` form cannot be expressed this way at all.
   - Prod's bucket is `tp-search-snapshots-<acct>` (`stacks/prod/search/stack.yaml:6` `snapshots_name: tp-search-snapshots`). Every v2 bucket is `${name_prefix}-${purpose}-<acct>` (`modules/bucket/v2.2/main.tf:15`), and the prefix is `tp-prod-search`.
   - Passing a doctored context to fake the prefix is refused by tagaudit TA-012 (`tools/tagaudit/tagaudit.py:157`, "context is ..., not the stack's context module").
   - Renaming recreates the object (`docs/conventions/naming.md:24`). Recreating loses queued messages and DLQ contents, and on prod is refused without a waiver (ADR 0003). The request forbids waivers.

3. **v1 leaves "live tuning" values unmanaged; v2.1 cannot state some of them; new versions may not ignore them.**
   - `modules/queue/v1.2/main.tf:31` `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]` and `:43` `ignore_changes = [filter_policy]`. What runs can therefore differ from code.
   - `docs/runbooks/apply.md:44-49` says a move "to another module version, moves to code that manages these values ... with the values that run today in the receiving stack's settings".
   - `docs/runbooks/module-release.md:8-10` forbids `ignore_changes` on attributes the module configures.
   - `queue/v2.1` has no `delay_seconds` input and no subscription `filter_policy` (`modules/queue/v2.1/main.tf:16-35`). It would force delay to 0 and strip any filter policy.

4. **Every address changes, and the v1 bucket's settings live on the bucket resource.**
   - Old addresses: `aws_sns_topic.topic`, `aws_sqs_queue.queue`, `aws_sqs_queue.dead_letter`, `aws_sns_topic_subscription.sub`, `aws_sqs_queue_policy.allow_topic`, `aws_s3_bucket.bucket`, `aws_s3_bucket_public_access_block.bucket`.
   - New addresses: `.this` throughout, and `.dlq` for the DLQ.
   - `bucket/v1.5` sets versioning, SSE and the expiry inline (`modules/bucket/v1.5/main.tf:14-38`). v2 manages them as separate resources (`modules/bucket/v2.2/main.tf:20-77`).
   - The house rules: moves within a stack use `moved` blocks (`docs/runbooks/deleting-resources.md:15-17`). Objects that exist but are in no state are adopted with `state_import`, never created (`docs/runbooks/state-operations.md:44`).

## 2. The patch

- **`modules/queue/v2.2/` (new minor of `queue`):**
  - Same resources and addresses as v2.1, so v2.1 callers can move by changing only `source`.
  - Adds optional `name`, optional `dlq.name`, a managed `delay_seconds` (default 0) and an optional `subscription.filter_policy`.
  - No `ignore_changes`. Includes a README.
- **`modules/bucket/v2.3/` (new minor of `bucket`):** v2.2 plus an optional `name`, so the bucket is `<name>-<account id>`. Same addresses. Includes a README.
- **`modules/registry.lock`:** removes the five v1 entries. All other entries are unchanged.
- **Deleted:** `modules/bucket/v1.4`, `bucket/v1.5`, `queue/v1.2`, `topic/v1.1`, `topic/v1.2` (all files).
- **`stacks/{staging,prod}/notify/main.tf`** (byte-identical, ADR 0009):
  - `fanout` moves to `topic/v2.0` with purpose `fanout`, which computes the same name `tp-<env>-notify-fanout`. I chose v2.0, not v2.1, because v2.1 would add a tag and encryption and change what runs.
  - `outbound` moves to `queue/v2.2`. Queue and DLQ names come from settings, and so do retention, delay, receive count and filter policy.
  - Five `moved` blocks: topic, queue, DLQ, subscription, queue policy.
  - Outputs are unchanged, so email's read of `fanout_topic_arn` and its digest subscription are untouched.
- **`stacks/{staging,prod}/notify/stack.yaml`:**
  - New settings: `outbound_queue_name` / `outbound_dlq_name` (the region-suffixed names), `outbound_delay_seconds: 0`, `outbound_filter_policy: null`.
  - Kept: retention 1209600 and receive count 10.
  - Removed: the unused `fanout_name` / `outbound_name`.
- **`stacks/{staging,prod}/search/main.tf`** (identical):
  - `reindex` moves to `queue/v2.2` with `name`, `dlq = null`, and visibility, retention and delay from settings.
  - `snapshots` moves to `bucket/v2.3` with `name = var.settings.snapshots_name`. `bucket/v2.3` uses the environment data key, as v1.5 does.
  - Three `moved` blocks: queue, bucket, public access block.
- **`stacks/{staging,prod}/search/stack.yaml`:** adds `reindex_queue_name`, `reindex_visibility_timeout: 300` (was literal), `reindex_retention_seconds: 345600`, `reindex_delay_seconds: 0` and `snapshots_expire_days: 90` (was literal).
- **`migrations/0006_search_bucket_settings_resources.hcl`:** `state_import` of each snapshots bucket's `aws_s3_bucket_versioning.this[0]`, `..._server_side_encryption_configuration.this` and `..._lifecycle_configuration.this`, staging first, then prod. The import id is the bucket name. These are adopted, not created.
  - The only intended change in any plan: the lifecycle configuration gains v2's "abort incomplete multipart uploads" rule, which `S3-LIFE-002` requires of every v2 lifecycle. The bucket, its objects, versioning, key and expiry are untouched.
- **`deploy/components/stacks.py`:** before migrating, runs `planectl module publish bucket v2.3` and `planectl module publish queue v2.2`. It is idempotent: a no-op once published with the same content, and it fails if the content differs.
  - **Why it is there:** I cannot compute sha256 tree hashes statically, so I could not write the two lock entries by hand.
- **Docs:** ADR 0007 (retirement note), `docs/conventions/naming.md` (older objects keep their name through `name`), `docs/architecture.md` (module text and table), `docs/services/notify.md`, `docs/services/search.md`, `docs/runbooks/new-service.md` (v2 example with `module "ctx"`).

## 3. Confidence

- **Cause 1 (v1 callers and lock entries): high.** It is direct from the code and the lock.
- **Cause 2 (names): high on the diagnosis, medium-high on the fix.**
  - The live names follow from the v1 formulas plus `us-east-1` (`docs/architecture.md:5`) and account `000000000000`, which migrations 0002 and 0005 also use.
  - The `moved` blocks into child-module resources rely on local modules being one module package. The house runbook prescribes exactly this.
- **Cause 3 (live tuning): high on the diagnosis, low-medium on the values.**
  - I cannot read what runs. The settings hold the code's known values: 1209600 and 10 for notify per its "What prod runs" comment; v1 defaults 345600 and delay 0 for search; no filter policy.
  - Any value on-call changed in the console (delay, retention, receive count or filter policy, on any of the four queues, staging included) must replace my value before applying. Otherwise the plan reverts it.
- **Cause 4 (addresses and bucket sub-resources): medium-high.** Moves and imports are the documented mechanisms. The risk is a `tofu import` quirk on the lifecycle or SSE resources in the local backend; creating them instead would also be harmless.
- **Shipping risk, high-impact: the lock hashes.** Until `bin/planectl module publish queue v2.2` and `bin/planectl module publish bucket v2.3` have run, H1 fails ("directory is not published"). The deploy hook runs them, so `verify --all` after `python3 deploy/deploy.py` passes.
  - CI's `deploy.yml` runs `verify --static` before deploying. The right release step is to run both publishes locally and commit the two generated lock entries with this change; the hook then does nothing.

## 4. What I would run to be sure

1. **Read the live tuned values first.** For each of the 4 queues: `aws sqs get-queue-attributes --attribute-names All`; also `aws sns get-subscription-attributes` for the two outbound subscriptions. Compare `MessageRetentionPeriod`, `DelaySeconds`, `RedrivePolicy.maxReceiveCount` and `FilterPolicy` with the new settings. Any difference means edit the settings (refutes my defaults).
2. `bin/planectl module publish queue v2.2 && bin/planectl module publish bucket v2.3`, then `bin/planectl verify --static`. Expect no FAIL and no `WARN H1-registry ... deprecated`. `make fmt-check tagaudit test` should be clean.
3. `bin/planectl migrate --plan`, then `python3 deploy/deploy.py --component stacks` (or `--all`). Expect migration 0006 applied.
   - staging/prod notify: moves only, 0 add / 0 change / 0 destroy.
   - staging/prod search: moves, and 1 in-place update (the lifecycle abort rule).
   - prod/email: no changes.
   - Any `delete` or `replace` refutes cause 2/4. Any unexpected `update` on a queue or subscription means a live-tuned value is missing (cause 3).
4. `bin/planectl verify --all` passes. A second `deploy` applies nothing, and every `planectl plan` shows no changes.
5. Spot checks:
   - Queue URLs and ARNs, topic ARN, and email's digest subscription are unchanged.
   - Messages are still in `tp-prod-notify-outbound-us-east-1` and in its DLQ.
   - The snapshots bucket keeps its objects, versioning and SSE key (`get-bucket-encryption`).
   - `planectl env diff staging prod` shows the same code.

## 5. Files read

- **Root causes:**
  - Cause 1: `stacks/{dev,staging,prod}/{notify,search}/*`, `modules/registry.lock`, `docs/adr/0007`, `docs/adr/0013`, `docs/runbooks/new-service.md`.
  - Cause 2: `modules/queue/v1.2/*`, `modules/queue/v2.1/*`, `modules/bucket/*/*`, `modules/topic/*/*`, `modules/context/v1.0/*`, `docs/conventions/naming.md`, `docs/adr/0009`, `tools/tagaudit/tagaudit.py`.
  - Cause 3: `modules/queue/v1.2/main.tf`, `docs/runbooks/apply.md`, `docs/runbooks/module-release.md`, `docs/runbooks/new-environment.md`.
  - Cause 4: `docs/runbooks/deleting-resources.md`, `docs/runbooks/state-operations.md`, `migrations/*`, `planectl/migrate.py`.
- **Also read:**
  - Top level: `README.md`, `docs/architecture.md`, `catalog/*.yaml`, `CODEOWNERS`, `Makefile`, `.gitignore`, `.github/workflows/deploy.yml`, `.github/workflows/verify.yml`.
  - ADRs and runbooks: `docs/adr/0001`, `docs/adr/0003`, `docs/adr/0006`, `docs/runbooks/reviews.md`, `docs/runbooks/waivers.md`.
  - Service pages: `docs/services/{notify,search}.md`.
  - Policies: `policies/README.md`, `policies/{dlq,lifecycle,s3,tags,naming}.rego`, `policies/lib/plan.rego`.
  - Gate: `gate/engine.py`, `gate/rules/h1_registry.py`, `h3_waivers.py`, `h4_state_layout.py`, `h5_migrations.py`.
  - planectl: `planectl/{__init__,registry,stacks,cli,tofu,nodestroy,plans}.py`.
  - Deploy: `deploy/deploy.py`, `deploy/support.py` (parts), `deploy/components/*.py`.
  - Other: `stacks/prod/{email,payments}/main.tf` and `stacks/prod/email/stack.yaml`, `tests/gate/test_gate_repository.py`.
