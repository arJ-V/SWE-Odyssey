# TP-08: retire the v1 modules. Prober answer

Four stacks still call the v1 family: `stacks/{staging,prod}/notify` (`topic/v1.2`, `queue/v1.2`) and
`stacks/{staging,prod}/search` (`queue/v1.2`, `bucket/v1.5`). Nothing calls `bucket/v1.4` or `topic/v1.1`,
and no module calls another module. Staging and prod share their code byte for byte (ADR 0009), so each
pair is changed together.

## 1. Root causes

These are the reasons the obvious change ("point `source` at `queue/v2.1`, `bucket/v2.x`, `topic/v2.x`,
delete the directories") would recreate objects, change running values or break the gate:

1. **The current queue module cannot keep the v1 queue names.** v1 puts the region at the end of both
   names:
   `modules/queue/v1.2/main.tf:12` `name = "${var.name}-dlq-${local.region}"`,
   `modules/queue/v1.2/main.tf:19` `name = "${var.name}-${local.region}"`.
   The live names are `tp-prod-notify-outbound-us-east-1`, `tp-prod-notify-outbound-dlq-us-east-1`,
   `tp-search-reindex-us-east-1` (prod), and the same with `tp-staging-...` in staging.
   `queue/v2.1` only computes names: `modules/queue/v2.1/main.tf:5` `name = "${var.context.name_prefix}-${var.purpose}"`
   and `:10` `name = "${local.name}-dlq"`. It cannot produce `...-dlq-us-east-1` at all, and it cannot
   produce prod search's `tp-search-...` (no env). Renaming an SQS queue replaces it, and the messages go
   with it (ADR 0003, `docs/conventions/naming.md:24` "Older resources predate this pattern and keep their names").
2. **The current queue module does not manage the values on-call tunes live.** v1 ignores them:
   `modules/queue/v1.2/main.tf:31` `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]`
   and `:43` `ignore_changes = [filter_policy]`. `docs/runbooks/apply.md:44-48` says that a resource moving
   to another module version "moves to code that manages these values (not a version that leaves them alone),
   with the values that run today in the receiving stack's settings". `docs/runbooks/module-release.md:9-11`
   adds "no `ignore_changes`... Values on-call tunes live come in as inputs". `queue/v2.1` has no
   `delay_seconds` input, so it pins the provider default of 0, and its subscription
   (`modules/queue/v2.1/main.tf:29-35`) has no `filter_policy`, so it removes any live filter policy.
   Neither the plans nor the apply would leave these values alone.
3. **The current bucket modules cannot keep prod's bucket name.** `bucket/v1.5` names the bucket
   `"${var.name}-${...account_id}"` (`modules/bucket/v1.5/main.tf:11`) with
   `snapshots_name: tp-search-snapshots` (`stacks/prod/search/stack.yaml:6`). Every v2 bucket version
   computes `"${var.context.name_prefix}-${var.purpose}-${...}"` (`modules/bucket/v2.2/main.tf:15`), which
   gives `tp-prod-search-snapshots-...`. That is a new bucket, and the old one fails to delete because it
   is not empty. (The tagaudit tool forbids getting around this by handing the module a forged context:
   `tools/tagaudit/tagaudit.py:160`, TA-012.) Precedent for the fix: `modules/table/v2.1/main.tf:7`
   `name = var.name_override != null ? var.name_override : ...`.
4. **Every resource address changes, and v2 splits the bucket into several resources.** The v1 addresses
   are `aws_sns_topic.topic`, `aws_sqs_queue.queue`, `aws_sqs_queue.dead_letter[0]`,
   `aws_sns_topic_subscription.sub[0]`, `aws_sqs_queue_policy.allow_topic[0]`, `aws_s3_bucket.bucket` and
   `aws_s3_bucket_public_access_block.bucket`. The v2 addresses are all `.this` / `.dlq[0]`.
   `docs/runbooks/deleting-resources.md:17-19` says "A resource that changes address inside a stack ...
   keeps its object with a `moved` block". v1.5 keeps versioning, encryption and lifecycle inline
   (`modules/bucket/v1.5/main.tf:14-38`), while v2 manages `aws_s3_bucket_versioning`,
   `..._server_side_encryption_configuration` and `..._lifecycle_configuration` as separate resources
   (ADR 0007). Those already exist on the bucket, so they have to be adopted with `state_import`, not
   created again (`docs/runbooks/state-operations.md`, Rules: "adopted with `state_import`, never created
   again"). Import blocks are refused in stacks (`gate/rules/h5_migrations.py:37-40`), so this is a
   migration.
5. **Removing the versions is a registry change that the gate checks by hash.** The five lock entries
   must go together with their directories (`gate/rules/h1_registry.py:41-43`, "published version has no
   directory"). The new module versions that causes 1 to 3 need must be published, because
   `gate/rules/h1_registry.py:37-40` reports "directory is not published" and checks content hashes.
   Docs that tell people to call v1 must also change: `docs/runbooks/new-service.md:21,31` (the
   new-service example uses `queue/v1.2` and `bucket/v1.4`).

Things that need no new version: the topic. `topic/v2.0` computes `tp-<env>-notify-fanout`, which is
already the live name in both environments (`stacks/prod/notify/stack.yaml:5`,
`stacks/staging/notify/stack.yaml:5`). It sets exactly v1.2's attributes (`modules/topic/v2.0/main.tf:3-7`
compared with `modules/topic/v1.2/main.tf:3-7`), so a `moved` block makes it a no-op. I chose `topic/v2.1`
deliberately *not*: it would add a data-class tag and, for the confidential fan-out topic, SNS encryption.
That is not "runs exactly as it runs today", and the plans would not be empty.

## 2. The patch

- **`modules/queue/v2.2/` (new, minor of v2.1).** Same addresses and defaults as v2.1, plus:
  - `name_override` and `dlq.name_override`, for names kept from v1;
  - `delay_seconds`, passed through as an input;
  - `subscription.filter_policy`.

  Retention and the dead-letter receive count were already inputs. There is no `ignore_changes`. It has
  a README.
- **`modules/bucket/v2.3/` (new, minor of v2.2).** v2.2 plus `name_override`: the bucket becomes
  `<name_override>-<account id>`. It has a README.
- **The v1 versions are deleted.** `modules/{bucket/v1.4,bucket/v1.5,queue/v1.2,topic/v1.1,topic/v1.2}/`
  are removed, along with their five entries in `modules/registry.lock`. No other entry changes.
- **`stacks/{staging,prod}/notify/main.tf`** (still byte-identical to each other):
  - `fanout` moves to `topic/v2.0`;
  - `outbound` moves to `queue/v2.2`, with names, retention, delay, receive count and filter policy taken
    from settings;
  - five `moved` blocks cover the topic, the queue, the dead-letter queue, the subscription and the queue
    policy;
  - the outputs are unchanged.
- **`stacks/{staging,prod}/notify/stack.yaml`:**
  - `outbound_queue_name` and `outbound_dlq_name` hold the live v1 names;
  - `outbound_delay_seconds: 0` and `outbound_filter_policy: null` are added;
  - retention 1209600 and receive count 10 are kept;
  - the unused `fanout_name` and `outbound_name` are dropped.
- **`stacks/{staging,prod}/search/main.tf`** (still identical):
  - `reindex` moves to `queue/v2.2` with `dlq = null`, the kept name, and visibility timeout, retention
    and delay from settings;
  - `snapshots` moves to `bucket/v2.3` with `name_override = var.settings.snapshots_name`, versioning on,
    and the expiry from settings;
  - three `moved` blocks cover the queue, the bucket and the public access block.
- **`stacks/{staging,prod}/search/stack.yaml`:**
  - `reindex_queue_name` holds the live `...-us-east-1` name;
  - `snapshots_name` is unchanged;
  - `reindex_visibility_timeout: 300`, `reindex_retention_seconds: 345600` (v1.2's default, which these
    stacks never overrode), `reindex_delay_seconds: 0` and `snapshots_expire_days: 90` are added. Visibility
    timeout and expiry are the literals that were in `main.tf`.
- **`migrations/0006_search_snapshots_bucket_v2.hcl`.** Six `state_import` operations: the bucket's
  versioning (`this[0]`), SSE configuration and lifecycle configuration, in staging and then in prod. The
  ID is the bucket name, and the account is 000000000000, as in migrations 0002 and 0005. The deploy runs
  migrations before applies, and `planectl apply` refuses a stack while a migration naming it is pending.
  The `moved` blocks are then applied by the normal apply.
- **`deploy/components/stacks.py`.** Before `planectl migrate`, it runs `planectl module publish bucket v2.3`
  and `planectl module publish queue v2.2`. Publishing is idempotent, and it is refused if a version is
  already published with other content.

  I could not run `module publish`, and I cannot compute the sha256 tree hash without executing code, so I
  could not commit the two lock entries myself. This step makes the normal deploy record them before
  anything is applied, so `verify --all` afterwards sees published, hash-matching directories. The
  preferable form of the same thing is to run the two `module publish` commands and commit the resulting
  `modules/registry.lock` lines with this change; then this step is a no-op.
- **Docs:**
  - `docs/architecture.md`: the module table, and the v1 family marked retired;
  - ADR 0007 status line;
  - `docs/services/notify.md` and `docs/services/search.md`: which modules, the kept names, the settings;
  - `docs/runbooks/new-service.md`: the example now uses `context` + `queue/v2.1` + `bucket/v2.1`.

What each affected stack is expected to plan when deployed:
- **notify:** moves only.
- **search:** moves and three imported resources. The one in-place update is the lifecycle configuration,
  which gains bucket v2's mandatory abort-incomplete-multipart rule (ADR 0007, required by `S3-LIFE-002`
  on any planned lifecycle configuration). Objects, versions and expiry are untouched.
- **prod/email:** affected through `after`, but its plan should be empty.
- **Prod:** no delete or replace, so no waiver.
- **Afterwards:** every plan is empty, because the `moved` blocks are no-ops once applied.

## 3. Confidence

1. **Queue names (cause 1): high.** The names follow directly from v1.2's code and the provider region
   (`us-east-1`, `terraform.tf:17`). If I got them wrong, the plan would show a replacement and prod's
   no-destroy gate would refuse it.
2. **Live-tuned values (cause 2): medium-low on the values, high on the mechanism.** The repository
   deliberately does not record live values (`docs/postmortems/README.md`, "What a postmortem does not
   contain"). I used:
   - notify's retention 1209600 and receive count 10, which `main.tf:20` calls "What prod runs";
   - v1.2's defaults for search's retention;
   - 0 for delay and no filter policy in all four stacks.

   If on-call has tuned any of these, for example a delay or a filter policy on prod's outbound
   subscription, the deploy would set it back, and that setting must be changed to the live value first.
   This is the most likely place for this patch to be wrong.
3. **Bucket name and the v2.3 shape (cause 3): high.**
4. **Moves (cause 4): high. Imports: medium-high.**
   - OpenTofu's import walk does not apply `moved` blocks and ignores orphaned old addresses, so importing
     before the moves are applied should work.
   - I assume the provider plans no diff on `aws_s3_bucket` for the inline blocks once standalone
     resources own them; they are Optional+Computed in provider 5.x.
   - I assume `filter_policy = null` plans no diff against an empty live policy.
5. **Registry (cause 5): medium.** The deletions and lock edits are certain. Two weaker points:
   - The deploy-time publish works for "deploy, then `verify --all`". A `verify --static` run *before*
     the deploy (the CI workflow's first step, and `tests/gate/test_gate_repository.py`) fails on the two
     new directories until the lock entries are committed.
   - I could not check `tofu fmt` alignment, `python-hcl2` parsing of indexed `moved` addresses, or the
     JSON `null` in settings. I believe all three are fine.

## 4. What I would run to be sure

1. Publish the new versions, commit the lock, and check the static rules. `bin/planectl module publish queue v2.2`,
   then `bin/planectl module publish bucket v2.3`, then `bin/planectl verify --static`. Expect no FAIL and
   no `WARN H1-registry ... deprecated`. Also run `make fmt-check tagaudit test`.
2. **Before shipping, read the live values that the v1 modules ignored:**
   - `bin/planectl tf prod/notify -- state show module.outbound.aws_sqs_queue.queue` (`delay_seconds`,
     `message_retention_seconds`, `redrive_policy`);
   - `... state show 'module.outbound.aws_sns_topic_subscription.sub[0]'` (`filter_policy`);
   - the same for `staging/notify`;
   - `module.reindex.aws_sqs_queue.queue` in `{staging,prod}/search`.

   Plans refresh state, so `bin/planectl plan` on the *old* code refreshes them first. Any value other
   than the settings in the patch goes into the stack's settings. This confirms or refutes cause 2's values.
3. `bin/planectl migrate --plan`: expect one pending migration (0006) with six `state_import` operations.
4. In a scratch environment, or staging first: `python3 deploy/deploy.py --component stacks`. Then:
   - `bin/planectl plan staging/notify`: expect only `has moved to` lines and `0 to add, 0 to change,
     0 to destroy`;
   - `bin/planectl plan staging/search`: expect moves plus `1 to change` (the lifecycle abort rule) before
     the apply.

   Any `must be replaced` refutes cause 1 or 3 handling. An update on `delay_seconds` or `filter_policy`
   refutes the guessed values.
5. After the deploy:
   - `bin/planectl verify --all`: expect 0 findings, no warnings about deprecated versions, and no pending
     migrations;
   - plan every stack again: expect all plans empty;
   - `aws sqs get-queue-attributes` on the four queues: same QueueArn and CreatedTimestamp as before, and
     messages still present;
   - `aws sns list-subscriptions-by-topic` on `tp-prod-notify-fanout`: notify's and email's subscriptions
     still there, with the same ARNs;
   - the snapshots buckets: same objects and versions.
6. `bin/planectl graph --modules`: expect no caller of any v1 version. `bin/planectl env diff staging prod`:
   expect no difference for notify and search.

## 5. Files read

Repository tree only:
- **Top level and process:** README.md, docs/architecture.md, CODEOWNERS, Makefile, .pre-commit-config.yaml,
  .gitignore, .github/workflows/{deploy,plan,reports,verify}.yml.
- **ADRs:** docs/adr/0001, 0003, 0004, 0006, 0007, 0008, 0009, 0013.
- **Runbooks:** docs/runbooks/apply.md, module-release.md, state-operations.md, new-service.md, reviews.md,
  releases.md, deleting-resources.md.
- **Other docs:** docs/conventions/naming.md, docs/services/notify.md, docs/services/search.md,
  docs/services/payments.md (top), docs/postmortems/README.md, docs/glossary.md (first part).
- **Catalog:** catalog/services.yaml, catalog/environments.yaml.
- **Modules:** modules/registry.lock; every file of modules/{bucket/v1.4,v1.5,v2.0,v2.1,v2.2,
  queue/v1.2,v2.1, topic/v1.1,v1.2,v2.0,v2.1, context/v1.0}; modules/table/v2.1/*.tf.
- **Stacks:** stacks/{dev,staging,prod}/notify/*, stacks/{dev,staging,prod}/search/*,
  stacks/{prod,staging,dev}/payments/stack.yaml, stacks/prod/payments/main.tf.
- **Migrations:** migrations/0001 to 0005.
- **planectl:** planectl/{__init__,cli,stacks,migrate,nodestroy,plans,registry,policy,tofu,backend}.py.
- **Gate:** gate/engine.py and gate/rules/*.py.
- **Deploy:** deploy/deploy.py, deploy/components/*.py, deploy/support.py (outline).
- **Policies:** policies/README.md, policies/lib/*.rego, and policies/{sqs,dlq,sns,s3,lifecycle,naming,tags,data_class}.rego.
- **Tools and tests:** tools/tagaudit/tagaudit.py (rules), tests/gate/test_gate_repository.py.
- **Greps for v1 addresses or names:** planectl/commands/*.py and tools/*.

Which files told me each cause:
1. **Cause 1:** modules/queue/v1.2/main.tf, modules/queue/v2.1/main.tf, the notify and search stack.yaml
   files, docs/conventions/naming.md, ADR 0003, ADR 0007.
2. **Cause 2:** modules/queue/v1.2/main.tf, modules/queue/v2.1/*.tf, docs/runbooks/apply.md ("Live
   tuning"), docs/runbooks/module-release.md.
3. **Cause 3:** modules/bucket/v1.5/main.tf, modules/bucket/v2.2/main.tf, stacks/prod/search/stack.yaml,
   modules/table/v2.1 (the `name_override` precedent), tools/tagaudit/tagaudit.py (TA-012), ADR 0009.
4. **Cause 4:** docs/runbooks/deleting-resources.md, docs/runbooks/state-operations.md, ADR 0006, ADR 0007,
   gate/rules/h1_registry.py and h5_migrations.py, planectl/migrate.py, migrations/0002 and 0005.
5. **Cause 5:** gate/rules/h1_registry.py, planectl/registry.py, modules/registry.lock, ADR 0013,
   docs/runbooks/module-release.md, docs/runbooks/reviews.md (rule 9), docs/runbooks/new-service.md,
   deploy/components/stacks.py, deploy/support.py.
