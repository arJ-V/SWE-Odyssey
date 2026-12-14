# TP-08: retire the v1 modules (static probe, run 2)

## 1. Root causes

The request is a refactor, so these "causes" are the things that stop a naive swap to the current modules from being a no-op.

1. **Four stacks still call v1 modules (staging and prod are the same code).**
   - `stacks/prod/notify/main.tf:8` `source = "../../../modules/topic/v1.2"` and `:14` `source = "../../../modules/queue/v1.2"` (staging/notify has the same lines 8 and 14).
   - `stacks/prod/search/main.tf:8` `source = "../../../modules/queue/v1.2"` and `:16` `source = "../../../modules/bucket/v1.5"` (staging/search has the same lines).
   - `bucket/v1.4` and `topic/v1.1` have no callers. Only `docs/runbooks/new-service.md:21,31` mentions them, as an example.
   - ADR 0009 requires staging's `main.tf` to be byte-identical to prod's, so each shared file gets one change and the names go in settings.

2. **The current modules cannot give the existing objects their names, so a plain swap recreates them.**
   - The v1 queue appends the region to both names: `modules/queue/v1.2/main.tf:19` `name = "${var.name}-${local.region}"` and `:12` `name = "${var.name}-dlq-${local.region}"`.
   - v2.1 builds `<prefix>-<purpose>` and `"${local.name}-dlq"` (`modules/queue/v2.1/main.tf:5,10`). No purpose produces both `X-us-east-1` and `X-dlq-us-east-1`.
   - Prod search names have no environment in them: `stacks/prod/search/stack.yaml:5-6` `reindex_name: tp-search-reindex` and `snapshots_name: tp-search-snapshots`. v2 names are always `tp-<env>-<service>-...` (`modules/bucket/v2.1/main.tf:14`, `modules/context/v1.0/outputs.tf:23`).
   - SQS names and S3 bucket names force replacement, which loses messages and data. In prod the no-destroy gate would refuse it. Staging is not protected (`catalog/environments.yaml:8-9`, ADR 0003 "Unprotected environments are not checked at all"), so there it would be recreated silently.
   - Fix: new versions `queue/v2.2` (`name_override`, `dlq.name_override`) and `bucket/v2.3` (`name_override`), following `table/v2.1`'s `name_override`.
   - The topic is not affected: `tp-<env>-notify-fanout` is exactly what `topic/v2.0` with purpose `fanout` produces.

3. **Live-tuned values hidden by v1's `ignore_changes` would be overwritten, and the subscription filter policy deleted.**
   - `modules/queue/v1.2/main.tf:31` `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]` and `:43` `ignore_changes = [filter_policy]`.
   - `queue/v2.1` manages retention and redrive, has no `delay_seconds` input (the provider default is 0) and no `filter_policy` input. Moving to it would reset the delay and drop any filter policy on the notify subscription, which breaks "messages and subscriptions included".
   - The house rules: `docs/runbooks/apply.md` "Live tuning" says to keep what runs and write it into settings. `docs/runbooks/module-release.md:8-10` says a new version manages every value it sets, with no `ignore_changes`.
   - Fix: `queue/v2.2` adds `delay_seconds` and `subscription.filter_policy` inputs and manages all four tunables. Each stack states the values in `stack.yaml`.

4. **Resource addresses change (`.queue/.dead_letter/.sub/.allow_topic/.topic/.bucket` become `.this/.dlq`), which would be a destroy plus create.**
   - v1: `modules/queue/v1.2/main.tf:10,18,35,47`, `modules/topic/v1.2/main.tf:3`, `modules/bucket/v1.5/main.tf:10,41`.
   - v2: `modules/queue/v2.1/main.tf:8,16,29,37`, `modules/topic/v2.0/main.tf:3`, `modules/bucket/v2.2/main.tf:14,41`.
   - Fix: `moved` blocks in each stack. They are allowed in stacks (ADR 0001 and `gate/rules/h1_registry.py:18`) and are applied by a recorded `planectl apply`.

5. **Removing the v1 versions has to keep `verify` green.**
   - H1 fails a published version with no directory (`gate/rules/h1_registry.py:41-43`), and also a directory or call that is not published (`:37-38`, `:65-67`).
   - So the 5 directories and their 5 lock entries go together, and the two new versions must be published. Publishing writes their sha256 (`planectl/registry.py:54-70`).

## 2. The patch

- **`modules/queue/v2.2/`** (new): v2.1 plus:
  - `name_override` (full queue name) and `dlq.name_override` (full DLQ name).
  - `delay_seconds` (default 0) and `subscription.filter_policy` (optional).
  - It manages retention, delay, redrive and filter policy, with no `ignore_changes`.
  - The queue policy JSON, raw delivery, SSE, DLQ retention (1209600) and tags are the same as v1 and v2.1.
- **`modules/bucket/v2.3/`** (new): v2.2 plus `name_override`. The bucket is `<name_override>-<account id>`, so the existing `snapshots_name` settings keep working unchanged.
- **`modules/registry.lock`**: the entries for `bucket/v1.4`, `bucket/v1.5`, `queue/v1.2`, `topic/v1.1` and `topic/v1.2` are removed. No other entry changes.
- **`modules/{bucket/v1.4,bucket/v1.5,queue/v1.2,topic/v1.1,topic/v1.2}/*`**: deleted (15 files).
- **`deploy/components/module_publish.py`** (new, ORDER 20): runs `bin/planectl module publish bucket v2.3` and `queue v2.2`. It is idempotent, and planectl refuses to change an already-published version.
  - This is here only because I could not compute the sha256 for the lock without running anything.
  - The normal way is to run those two commands and commit the lock; then this component can be dropped.
- **`stacks/{staging,prod}/notify/main.tf`** (identical):
  - `fanout` becomes `topic/v2.0`, purpose `fanout` (same name).
  - `outbound` becomes `queue/v2.2`, with the names, retention, delay, receive count and filter policy read from settings.
  - Five `moved` blocks (topic, queue, DLQ, subscription, queue policy).
- **`stacks/{staging,prod}/notify/stack.yaml`**:
  - `outbound_name` and `outbound_dlq_name` now hold the real names (`tp-<env>-notify-outbound-us-east-1` and `...-outbound-dlq-us-east-1`).
  - New `outbound_delay_seconds: 0` and `outbound_filter_policy: null`. Retention 1209600 and receive count 10 are kept.
  - The unused `fanout_name` is removed.
- **`stacks/{staging,prod}/search/main.tf`** (identical):
  - `reindex` becomes `queue/v2.2`: name from settings, `visibility_timeout = 300`, `dlq = null`, retention and delay from settings.
  - `snapshots` becomes `bucket/v2.3`: name from settings, versioning on, `expire_days = 90`.
  - Three `moved` blocks.
  - The first apply only creates the standalone versioning, encryption and lifecycle resources on each existing bucket (same KMS key, same 90-day expiry, plus v2's abort-incomplete-uploads rule). Nothing is replaced.
- **`stacks/{staging,prod}/search/stack.yaml`**: `reindex_name` now holds the full name (`...-reindex-us-east-1`), plus `reindex_retention_seconds: 345600` and `reindex_delay_seconds: 0`.
- **Docs**:
  - ADR 0007: v1 marked retired, `name_override`, how the move was done.
  - ADR 0008: no longer cites `bucket/v1.5`.
  - ADR 0009: literal names now come via `name_override`.
  - `architecture.md`: v1 described as retired.
  - `runbooks/new-service.md`: the example now uses v2.

No waiver, no migration, and no other published version is touched. Dev is unchanged.

## 3. Confidence

- **Cause 1 (which stacks): high.** It is a direct read of every stack.
- **Cause 2 (names and the new override versions): high on the diagnosis, medium on the mechanics.** The name arithmetic is certain. I am relying on, but did not run, these behaviours: `coalesce(try(...))` in a local, and OpenTofu accepting root `moved` blocks that point inside local child modules (same package).
- **Cause 3 (live tuning): high that it matters, low that my values are right.**
  - The 1209600 retention and receive count 10 for notify come from the existing settings ("What prod runs").
  - These are guesses at what runs (the old code defaults): delay 0 everywhere, no filter policy, and reindex retention 345600. Live tuning hidden by `ignore_changes` cannot be seen without the live system. If the seed tuned any of them, the first apply changes a live value and the ticket fails until the settings are corrected.
- **Cause 4 (moved blocks): medium-high.** Standard refactoring, but not run.
- **Cause 5 (registry and verify): medium.** `verify --all` passes only after `module_publish` has written the two hashes into `modules/registry.lock` in this working tree. Run before the deploy (or in a fresh checkout), H1 fails for `queue/v2.2` and `bucket/v2.3`.
- Residual provider assumptions:
  - `redrive_policy` and `filter_policy_scope` are Optional+Computed in AWS provider 5.82.2.
  - The `aws_s3_bucket` inline versioning, SSE and lifecycle attributes are Computed, so dropping them from the config produces no diff. v2.1 and v2.2 already rely on this.

## 4. What I would run to be sure

1. **Read the live tuned values before shipping and put them in the settings.**
   - Queues: `aws sqs get-queue-attributes --attribute-names All` on `tp-{staging,prod}-notify-outbound-us-east-1`, `tp-staging-search-reindex-us-east-1` and `tp-search-reindex-us-east-1`. Check `MessageRetentionPeriod`, `DelaySeconds` and `RedrivePolicy.maxReceiveCount`.
   - Subscriptions: `aws sns list-subscriptions-by-topic` on `tp-{staging,prod}-notify-fanout`, then `get-subscription-attributes` (`FilterPolicy`).
   - Any value that differs from my settings refutes cause 3 as patched. Correct that setting.
2. Run `bin/planectl module publish queue v2.2` and `bin/planectl module publish bucket v2.3`, then `bin/planectl verify --static`. Expect no FAIL and no v1 deprecation WARN.
3. `bin/planectl env diff staging prod`: expect notify and search to show "same code".
4. Plan the four stacks with `bin/planectl plan {staging,prod}/{notify,search}`.
   - Expect the notify plans to show only moves: no-op with `previous_address`, 0 to add, change, destroy or replace.
   - Expect each search plan to add 3 per stack (versioning, SSE and lifecycle on the snapshots bucket), with no destroy or replace.
   - `bin/planectl verify-no-destroy prod/notify` and `prod/search` should report 0.
   - Any replace on a queue, bucket or topic refutes cause 2 or 4.
5. Run `python3 deploy/deploy.py --all`, then `bin/planectl verify --all` (expect exit 0) and `bin/planectl plan --all --json-out-dir /tmp/p`. Expect every summary to read "0 to add, 0 to change, 0 to destroy".
6. After the deploy, confirm nothing was lost or renamed:
   - SQS queue URLs and ARNs and the SNS subscription ARN are unchanged.
   - `ApproximateNumberOfMessages` is preserved.
   - The bucket object counts are unchanged.
   - `list-object-versions` shows the same objects.

## 5. Files read

- **Docs**: README.md, docs/architecture.md, docs/adr/0001–0009, docs/conventions/naming.md, and docs/runbooks/{apply,module-release,new-environment,new-service,state-operations,waivers}.md
- **Catalog**: catalog/environments.yaml, catalog/services.yaml
- **Modules**: every file under modules/ (bucket v1.4/v1.5/v2.0/v2.1/v2.2, queue v1.2/v2.1, topic v1.1/v1.2/v2.0, table v2.0/v2.1, context, remote, role, param, kms) and modules/registry.lock
- **Stacks**: every `stacks/*/*/main.tf` and `stack.yaml`, plus stacks/prod/search/terraform.tf and stacks/prod/payments/terraform.tf
- **planectl**: planectl/{__init__,backend,cli,journal,migrate,nodestroy,plans,policy,registry,stacks,tofu}.py
- **Gate**: gate/engine.py and gate/rules/{h1_registry,h2_catalog,h2_policy_tests,h3_waivers,h4_state_layout,h5_migrations}.py
- **Policies**: policies/*.rego and policies/lib/plan.rego
- **Deploy and other**: deploy/deploy.py, deploy/support.py (start, the terraplane helpers, the list of functions), deploy/components/*.py, migrations/*.hcl, tools/legacy/tfwrap.sh, bin/planectl, .gitignore

Which files settled each cause:
- **Cause 1**: the stack `main.tf` files, `modules/registry.lock`, ADR 0009.
- **Cause 2**: `modules/queue/v1.2/main.tf`, `modules/queue/v2.1/main.tf`, `modules/bucket/v1.5/main.tf`, `modules/bucket/v2.*/main.tf`, `modules/context/v1.0/outputs.tf`, the prod/search `stack.yaml`, `modules/table/v2.1` (precedent), `catalog/environments.yaml`, ADR 0003.
- **Cause 3**: `modules/queue/v1.2/main.tf`, `modules/queue/v2.1/*`, `docs/runbooks/apply.md`, `docs/runbooks/module-release.md`, the notify `stack.yaml` files.
- **Cause 4**: the v1 and v2 module `main.tf` files, `gate/rules/h1_registry.py`, ADR 0001, `planectl/nodestroy.py`.
- **Cause 5**: `gate/rules/h1_registry.py`, `planectl/registry.py`, `planectl/cli.py`, `deploy/support.py`, `docs/runbooks/module-release.md`.
