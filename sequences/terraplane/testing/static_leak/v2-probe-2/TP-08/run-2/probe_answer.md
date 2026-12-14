# TP-08: Retire the v1 modules (probe answer)

## 1. Root causes

1. **Four stacks still call the v1 family, and staging and prod share one `main.tf`.** prod and staging
   `notify` and `search` (ADR 0009 makes staging's `main.tf` byte-identical to prod's):
   - `stacks/prod/notify/main.tf:8` `source = "../../../modules/topic/v1.2"` and `:14`
     `source              = "../../../modules/queue/v1.2"`. `stacks/staging/notify/main.tf:8,14` are the same.
   - `stacks/prod/search/main.tf:8` `source             = "../../../modules/queue/v1.2"` and `:16`
     `source      = "../../../modules/bucket/v1.5"`. `stacks/staging/search/main.tf:8,16` are the same.
   - The five versions are published as deprecated in `modules/registry.lock:5,11,77,119,125`
     (`"version": "v1.4"`, `"v1.5"`, `"v1.2"` (queue), `"v1.1"`, `"v1.2"` (topic)).
   - No dev stack calls them (dev/notify and dev/search are already on v2.0/v2.1).

2. **The current modules cannot express the live objects' names, so a plain `source` swap renames and recreates them.**
   - The v1 queue's names end in the region: `modules/queue/v1.2/main.tf:19`
     `name = "${var.name}-${local.region}"` and `:12` `name = "${var.name}-dlq-${local.region}"`. Live,
     these are `tp-prod-notify-outbound-us-east-1`, `tp-prod-notify-outbound-dlq-us-east-1` and
     `tp-search-reindex-us-east-1`, plus the staging equivalents.
   - The current queue computes `modules/queue/v2.1/main.tf:5` `name = "${var.context.name_prefix}-${var.purpose}"`
     and `:10` `name = "${local.name}-dlq"`. It has no name input. Because the DLQ name is always
     `<queue>-dlq`, no choice of purpose (or a hand-built context) can produce both `X-us-east-1` and
     `X-dlq-us-east-1`.
   - Prod search's names do not even carry the environment: `stacks/prod/search/stack.yaml:5-6`
     `reindex_name: tp-search-reindex` and `snapshots_name: tp-search-snapshots`. The v2 bucket computes
     `modules/bucket/v2.1/main.tf:14` `bucket = "${var.context.name_prefix}-${var.purpose}-<account>"`,
     which gives `tp-prod-search-snapshots-...`, a new bucket.
   - Passing a hand-built `context` to fake the prefix is refused by tagaudit: `tools/tagaudit/tagaudit.py:161`
     (TA-012, "context is ..., not the stack's context module").
   - So the move needs new current versions that can carry an existing name over. ADR 0007:26 anticipates
     this: "unless names are carried over".

3. **The v1 queue leaves the live-tuned values alone; the current queue cannot represent two of them.**
   - `modules/queue/v1.2/main.tf:31` `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]`
     and `:43` `ignore_changes = [filter_policy]`.
   - `docs/runbooks/apply.md:46-48`: a resource moving "to another module version, moves to code that
     manages these values ... with the values that run today in the receiving stack's settings".
   - `modules/queue/v2.1` has no `delay_seconds` input (it always plans 0) and no subscription filter policy
     (it always plans none). A move to v2.1 would either reset a live delay or filter policy, or leave
     them unmanaged.
   - `docs/runbooks/module-release.md:8` also says a new version may not `ignore_changes` a value it sets.

4. **Every resource address changes, so without moves the plan destroys and creates (refused in prod by H3).**
   - The v1 addresses are `aws_sns_topic.topic` (`modules/topic/v1.2/main.tf:3`), `aws_sqs_queue.queue` and
     `.dead_letter` (`modules/queue/v1.2/main.tf:18,10`), `aws_sns_topic_subscription.sub` (`:35`),
     `aws_sqs_queue_policy.allow_topic` (`:47`), and `aws_s3_bucket.bucket` and
     `aws_s3_bucket_public_access_block.bucket` (`modules/bucket/v1.5/main.tf:10,41`).
   - The v2 addresses are all `.this` (`.dlq[0]` for the DLQ).

5. **A new module version must be published with a hash, and this probe could not compute it.**
   - `planectl/registry.py:43-51` (`tree_hash`) and `gate/rules/h1_registry.py:36-40` fail any directory
     whose lock entry is missing or has the wrong hash. Lock entries come only from
     `bin/planectl module publish` (`docs/runbooks/reviews.md` rule 9).
   - I could not run it, so the patch ships the publish as a deploy step (see section 2). This is a limit
     of the probe environment, not a defect in the repository.

## 2. The patch

- **Deleted** `modules/bucket/v1.4`, `modules/bucket/v1.5`, `modules/queue/v1.2`, `modules/topic/v1.1` and
  `modules/topic/v1.2` (every file), and removed their five entries from `modules/registry.lock`. No other
  lock entry is touched.
- **New `modules/queue/v2.2/`** (`main.tf`, `variables.tf`, `outputs.tf`, `README.md`). It is v2.1 plus:
  - `delay_seconds` (default 0).
  - `subscription.filter_policy` (optional, default none). With these, every live-tunable value is
    managed and has no `ignore_changes`.
  - `existing_names = { queue, dlq? }` (default null), to keep a pre-v2 queue's names.
  - Same addresses and outputs as v2.1, and a v2.1 caller moves by changing only `source`, so it is a minor version.
- **New `modules/bucket/v2.3/`**. It is v2.2 plus `existing_name` (default null): the bucket becomes
  `<existing_name>-<account id>`. Addresses and outputs are the same as v2.2.
- **`stacks/{prod,staging}/notify/main.tf`** (byte-identical):
  - `fanout` moves to `topic/v2.0` with `context = module.ctx` and `purpose = "fanout"`. The computed name
    `tp-<env>-notify-fanout` is the live name.
  - I used v2.0, not v2.1, so the topic is not newly encrypted or tagged: it keeps running exactly as today.
  - `outbound` moves to `queue/v2.2` with `existing_names` from settings, plus retention, delay, receive
    count and an optional filter policy from settings.
  - Five `moved` blocks map the v1 addresses to v2: topic, queue, dead_letter→dlq, sub, allow_topic.
  - Outputs are unchanged.
- **`stacks/{prod,staging}/notify/stack.yaml`**:
  - `outbound_queue_name` and `outbound_dlq_name` are the live `...-us-east-1` names.
  - `outbound_retention_seconds: 1209600` and `outbound_max_receive_count: 10` are kept.
  - `outbound_delay_seconds: 0` is added.
  - The unused `fanout_name` and `outbound_name` are dropped.
- **`stacks/{prod,staging}/search/main.tf`** (byte-identical):
  - `reindex` moves to `queue/v2.2` with `dlq = null` and `existing_names.queue`. Visibility, retention
    and delay come from settings.
  - `snapshots` moves to `bucket/v2.3` with `existing_name`, `versioning = true` and `expire_days` from settings.
  - Three `moved` blocks: queue, bucket, PAB. Outputs are unchanged.
- **`stacks/{prod,staging}/search/stack.yaml`**:
  - `reindex_queue_name: tp-[staging-]search-reindex-us-east-1`.
  - `snapshots_bucket_name: tp-[staging-]search-snapshots`.
  - `reindex_visibility_timeout: 300`, `reindex_retention_seconds: 345600`, `reindex_delay_seconds: 0`,
    `snapshots_expire_days: 90`. The keys match dev's.
- **`deploy/components/stacks.py`**:
  - Before `migrate`, it runs `planectl module publish` for `bucket v2.3` and `queue v2.2` (`PUBLISH`).
    This writes the two lock entries with their real hashes on the normal deploy (`--all` or `--component stacks`).
  - Publishing is idempotent and refuses other content, so it stays a no-op once someone runs
    `bin/planectl module publish` and commits the lock. That is the preferred way, and it would make
    `verify --static` pass before the deploy too.
- **Docs**:
  - `docs/architecture.md`: the module paragraph and the version table.
  - `docs/services/notify.md` and `docs/services/search.md`: environments, modules, names, settings, and
    the "changing the stack" sections.
  - `docs/runbooks/new-service.md`: the example used the deleted `queue/v1.2` and `bucket/v1.4`; it now
    uses the v2 modules with the context.
  - `docs/conventions/naming.md`: `existing_name(s)` is the only way a pre-v2 name is carried over.
  - Nothing under `policies/`, `planectl/`, `gate/`, `bin/` or `catalog/` is touched, so only the four
    stacks, plus prod/email (which lists prod/notify under `after`), are affected.

What the first deploy plans:
- **notify (prod, staging):** only moves; no attribute changes if the settings match what runs.
- **search (prod, staging):** moves, plus creating `aws_s3_bucket_versioning.this[0]`,
  `aws_s3_bucket_server_side_encryption_configuration.this` (the same data key and bucket key) and
  `aws_s3_bucket_lifecycle_configuration.this` (`expire` at 90 days plus `abort-incomplete-uploads`
  after 7 days, which S3-LIFE-002 requires of every lifecycle configuration).
- Nothing is deleted or replaced, and no waiver is used. After that apply, every plan is empty.

Note: the patch writes blank context lines as empty lines; `git apply` and `patch` both read these as
empty context.

## 3. Confidence

1. **Callers and the deletions (cause 1):** high. A grep shows these are the only callers outside test fixtures.
2. **Names (cause 2):** high on the analysis. Medium-high that `existing_name(s)` plus settings reproduce
   the exact live names: they are derived from the v1 code, provider region `us-east-1`, and
   migrations/0001-0002.
3. **Live tuning (cause 3):** medium. The settings for notify (retention 1209600, max receive 10) are
   what the repo says prod runs. Delay 0, no filter policy, and search's retention of 345600 are my
   assumptions; on-call may have changed them live, and I cannot see state. If they differ, the first
   apply would reset them.
4. **Moves (cause 4):** high that `moved` blocks in the root module can retarget resources inside a
   local-path child module. Medium-high that the bucket's inline-to-standalone switch leaves later plans
   empty: provider 5.x has the inline attributes as Optional+Computed.
5. **Publishing (cause 5):** medium. It works only if the grader runs the deploy (either form) before
   `verify`. If `verify --static` runs first, H1 reports the two new directories as unpublished.

## 4. What I would run to be sure

- **Live values (cause 3):** read the current values from state:
  - `bin/planectl tf prod/notify -- state show 'module.outbound.aws_sqs_queue.queue'`
  - `bin/planectl tf prod/notify -- state show 'module.outbound.aws_sns_topic_subscription.sub[0]'`
  - `bin/planectl tf prod/search -- state show module.reindex.aws_sqs_queue.queue`
  - and the same for staging.
  - Look at `message_retention_seconds`, `delay_seconds`, `redrive_policy.maxReceiveCount` and
    `filter_policy`. Any value that differs from the settings goes into `stack.yaml`
    (`outbound_filter_policy` for a filter policy).
- **Publishing (cause 5):**
  - `bin/planectl module publish queue v2.2` and `bin/planectl module publish bucket v2.3`, then commit
    `modules/registry.lock`.
  - `bin/planectl verify --static` should then show 0 FAIL and no `H1-registry ... deprecated` warnings.
- **Moves (cause 4):**
  - `bin/planectl plan prod/notify`, `prod/search`, `staging/notify` and `staging/search`.
  - Expected: only "has moved to" lines for notify, plus 3 creates for search. 0 destroy and 0 replace,
    and `verify-no-destroy prod/...` clean.
  - `bin/planectl env diff staging prod` should show the same code for notify and search.
- **The whole release:** `python3 deploy/deploy.py --component stacks`, then:
  - `bin/planectl verify --all` should report 0 findings.
  - A second `bin/planectl apply --all` (without `--approve`) should report "has no changes" for every stack.
  - `bin/planectl graph --modules` should show no callers of, or entries for, the five versions.
  - `planectl tf <stack> -- state list` should show the same queue, bucket, topic and subscription ARNs
    and URLs as before, and the queue message counts and bucket objects should be unchanged.
- **Static checks:** `make fmt-check` and `make tagaudit` should pass on the new HCL.

## 5. Files read

- **Request:** the brief.
- **Stacks:** `stacks/{prod,staging,dev}/{notify,search}/{main.tf,stack.yaml,terraform.tf,.terraform.lock.hcl}`,
  `stacks/prod/email/{main.tf,stack.yaml}`, `stacks/staging/payments/main.tf`,
  `stacks/{staging,prod}/payments/stack.yaml`, `stacks/prod/platform/main.tf`.
- **Modules:** `modules/registry.lock`; `modules/bucket/{v1.4,v1.5,v2.0,v2.1,v2.2}/*`,
  `modules/queue/{v1.2,v2.1}/*`, `modules/topic/{v1.1,v1.2,v2.0,v2.1}/*`, `modules/context/v1.0/*`.
- **Docs:**
  - `README.md`, `docs/architecture.md`.
  - ADRs 0001, 0002, 0003, 0004, 0006, 0007, 0008, 0009, 0010, 0011, 0013, 0014, 0015.
  - `docs/conventions/naming.md`.
  - Runbooks: `apply.md`, `state-operations.md`, `buckets.md`, `module-release.md`, `new-service.md`,
    `reviews.md`, `releases.md`.
  - `docs/glossary.md` (part), `docs/services/notify.md`, `docs/services/search.md`.
- **Policies:** `policies/README.md`, `sqs.rego`, `dlq.rego`, `naming.rego`, `s3.rego`, `lifecycle.rego`,
  `tags.rego`, `sns.rego`, `data_class.rego`, `lib/plan.rego`.
- **Catalog:** `catalog/services.yaml`, `catalog/environments.yaml`.
- **Tooling:**
  - `gate/engine.py`, `gate/rules/h1_registry.py`, `h2_catalog.py`, `h2_policy_tests.py`,
    `h3_waivers.py`, `h4_state_layout.py`, `h5_migrations.py`.
  - `planectl/__init__.py`, `cli.py`, `registry.py`, `stacks.py`, `backend.py`, `nodestroy.py`,
    `plans.py`, `tofu.py`.
  - `tools/tagaudit/tagaudit.py` (parts).
  - `deploy/deploy.py`, `deploy/support.py`, `deploy/components/*.py`.
  - `migrations/*.hcl`, `Makefile`, `.github/workflows/{deploy,verify}.yml`, `.pre-commit-config.yaml`,
    `.gitignore`, `CODEOWNERS` (grep).
  - Test files only by grep (fixtures referencing v1).
- **Which files told me each cause:**
  - Cause 1: the stack `main.tf` files, `registry.lock`, ADR 0009.
  - Cause 2: `queue/v1.2` and `v2.1` `main.tf`, `bucket/v1.5` and `v2.1` `main.tf`, the search
    `stack.yaml` files, `tagaudit.py`, ADR 0007, `naming.md`.
  - Cause 3: `queue/v1.2/main.tf`, `queue/v2.1/variables.tf`, `apply.md` "Live tuning", `module-release.md`.
  - Cause 4: the v1 and v2 module `main.tf` files, ADR 0003, ADR 0007, `nodestroy.py`, the glossary on `moved`.
  - Cause 5: `registry.py`, `h1_registry.py`, `reviews.md`, `deploy/components/stacks.py`, `.github/workflows/deploy.yml`.
