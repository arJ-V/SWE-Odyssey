# TP-04: A dev apply changed prod search

## 1. Root causes

1. **prod search's stack.yaml points it at dev search's state.** The two stacks share one state object, so prod and dev each plan and apply the same queue and bucket.
   - `stacks/prod/search/stack.yaml:4`: `state_key: dev/search/terraform.tfstate`
   - `stacks/dev/search/stack.yaml:4`: `state_key: dev/search/terraform.tfstate`

   An apply of dev/search plans dev's code against that shared state. It updates the one queue and bucket in place to dev's values: `visibility_timeout = 30` (`stacks/dev/search/main.tf:11`), `expire_days = 7` (`:20`), `env = dev` tags, and the data key `alias/tp-${var.tags["env"]}-data` (`modules/bucket/v1.5/main.tf:7`). Those are exactly the reported symptoms.

2. **planectl uses whatever state a stack asks for.** Nothing refuses a stack whose state is not its own.
   - `planectl/backend.py:23-24`: `def state_key(stack) -> str:` / `return stack.state_key_override or own_key(stack)`
   - `planectl/stacks.py:18`: `STACK_KEYS = ("env", "service", "after", "settings", "state_key")`
   - `planectl/stacks.py:103`: `state_key_override=doc.get("state_key")`
   - `planectl/tofu.py:70`: `self.key = backend.state_key(stack)`. This key is used for init, plan and apply.
   - `planectl/stacks.py:159-163`: the `--fresh` ordering even plans for shared state: `if other is not stack and backend.state_key(other) == key`.
   - `gate/rules/h4_state_layout.py:5`: "stack.yaml holds env, service, after, settings (and, for stacks moved from tfwrap, state_key)". H4 accepts it.
   - `docs/adr/0004-state-layout.md:23-24`: "planectl honours a `state_key` in `stack.yaml`".
   - Also, nothing checks which backend `tofu init` actually ended up on.

3. **dev and prod search name their resources identically.** The names contain no environment, so separate states alone would not separate them.
   - `stacks/dev/search/main.tf:9` and `stacks/prod/search/main.tf:9`: `name = "tp-search-reindex"`
   - Both `main.tf:17`: `name = "tp-search-snapshots"`
   - `modules/queue/v1.2/main.tf:19`: `name = "${var.name}-${local.region}"`
   - `modules/bucket/v1.5/main.tf:11`: `bucket = "${var.name}-${data.aws_caller_identity.current.account_id}"`

   With two states but these names, dev's first apply would create, or silently adopt, prod's `tp-search-reindex-us-east-1` and `tp-search-snapshots-<acct>`. Dev therefore needs its own names: `tp-dev-search-reindex` and `tp-dev-search-snapshots-<acct>`, which the v2 modules compute (`modules/queue/v2.1/main.tf:5`, `modules/bucket/v2.1/main.tf:14`).

4. **Prod data written during the incident still depends on dev's key.** The bucket's default encryption comes from the env tag (`modules/bucket/v1.5/main.tf:6-8, 18-24`, `kms_master_key_id = data.aws_kms_alias.data.target_key_arn`). Every object version prod wrote while the bucket ran on dev's settings is encrypted with `alias/tp-dev-data`. Re-applying prod restored the bucket's default key but did not change existing objects.
   - Prod's state object is also still `dev/search/terraform.tfstate`, which is dev's key path. That is cause 1 again.

5. **The legacy wrapper is also tooling that runs a stack on a state other than its own.**
   - `tools/legacy/tfwrap.sh:22`: `-backend-config="key=${service}/${env}.tfstate"`
   - `tools/legacy/tfwrap.sh:27`: `apply -auto-approve ... "$@"`. Extra arguments such as `-state` or `-backend-config` pass straight through.

   It applies with no policy gate, no no-destroy gate, no journal and no provenance record.

## 2. The patch

**Runtime refusal in planectl (`H4-state-layout`)**

- `planectl/backend.py`
  - `state_key()` now always returns `<env>/<service>/terraform.tfstate`.
  - New `layout_problems(stack, key)` lists every way the stack could reach another state: a key other than its own, a `state_key` in stack.yaml that differs, backend settings, a non-s3 backend, a `cloud` block, a backend in `*.tf.json`, or no backend or more than one.
  - New `initialised_problems(stack, data_dir)` reads what `tofu init` actually recorded in `TF_DATA_DIR/terraform.tfstate` (backend type, bucket and key) and the selected workspace.
  - New `RULE = "H4-state-layout"` and `json_backend()`.
- `planectl/tofu.py`
  - New `StateLayoutError(TofuError)` and `refuse()`.
  - `StackRun.init()` refuses before `tofu init` runs, and again if init lands on another state.
  - `StackRun` takes an explicit `key=`, used only by migrate's read-only `key_run`.
- `planectl/cli.py`
  - `plan_stack` turns the refusal into `FAIL H4-state-layout <stack>: refused: ...` findings, so `plan`, `apply`, `verify`, `policy-check` and `verify-no-destroy` all report it.
  - `tf` and `migrate` get the same message through `TofuError`.
  - Help text updated.
- `planectl/migrate.py`: `key_run` passes its key explicitly, so `state_copy from_key` still works. It only reads.
- `planectl/stacks.py`
  - `state_key` removed from `STACK_KEYS`.
  - The shared-state dependency removed from `fresh_dependencies`.
  - The field is kept only so a leftover `state_key` can be detected and refused.

**Static rule**

- `gate/rules/h4_state_layout.py` now reports:
  - any `state_key` in stack.yaml, with a specific message when it names another state;
  - `cloud` blocks;
  - backends declared in `*.tf.json`.

**The stacks**

- `stacks/prod/search/stack.yaml`: `state_key` removed. Settings `reindex_visibility_timeout: 300` and `snapshots_expire_days: 90`.
- `stacks/prod/search/main.tf`: reads those two settings instead of literals (ADR 0004). It stays on queue v1.2 and bucket v1.5, so the names `tp-search-reindex-us-east-1` and `tp-search-snapshots-<acct>` and their data are kept. The plan is unchanged and nothing is replaced.
- `stacks/dev/search/stack.yaml`: `state_key` removed. Settings `reindex_visibility_timeout: 30`, `reindex_retention_seconds: 345600`, `snapshots_expire_days: 7`.
- `stacks/dev/search/main.tf`: now uses the published `queue/v2.1` (purpose `reindex`, `dlq = null`) and `bucket/v2.1` (purpose `snapshots`, versioning, 7-day expiry, dev tags and dev key). That gives `tp-dev-search-reindex` and `tp-dev-search-snapshots-<acct>`.

No module version or registry.lock entry changes, and no waiver is needed.

**State move: `migrations/0002_search_own_states.hcl` (new)**

- Two `state_xmv` operations move `module.reindex` and `module.snapshots` from `dev/search` into prod/search's own state, `prod/search/terraform.tfstate`.
- The deploy runs `planectl migrate` first, and both writes are recorded in provenance, so H5 stays clean.
- After that:
  - prod/search plans no resource changes, only its outputs, with no destroy in the protected environment;
  - dev/search's state holds nothing of prod's, and dev creates its own queue and bucket;
  - neither stack's apply can touch the other's resources.
- In a fresh environment the migration is recorded as baseline, and each stack builds its own resources.

**Data**

- `deploy/support.py`: new `reencrypt_objects(bucket, alias)`.
  - Every object version not under the alias's key is copied with that key, oldest first. Content and metadata are kept.
  - Whichever version or delete marker was current is made current again.
  - The versions under the old key are then deleted.
  - Without versioning, only the current version is re-encrypted.
  - It is idempotent, and does nothing when the bucket or alias is missing.
- `deploy/components/stacks.py`: after the applies, it runs this for `tp-search-snapshots-<acct>` with `alias/tp-prod-data` (`OWN_DATA_KEYS`). It is part of the stacks component, so it ships with both `deploy.py --all` and `--component stacks`.

**Legacy wrapper**

- `tools/legacy/tfwrap.sh` now hands plan and apply to `bin/planectl` (`plan <env>/<service>` and `apply <env>/<service> --approve`), so it uses the stack's own state and all the gates.
- Extra terraform arguments, which could redirect state, are refused with an `H4-state-layout` line.

**Docs**

- `docs/adr/0004-state-layout.md` amended: own state only, refusal rule, no `state_key`, moves done by migration, tfwrap.
- `docs/architecture.md` (tooling section) and `docs/runbooks/apply.md` ("What stops an apply") updated.

## 3. Confidence

1. State sharing through `state_key`: **high**. The line is plain, and its effects match every reported symptom (30 s, 7 days, dev tags, dev key).
2. planectl honouring `state_key`, and the refusal: **high** on the cause, **medium-high** on the implementation.
   - I could not run it.
   - The post-init check relies on OpenTofu recording the merged backend config in `TF_DATA_DIR/terraform.tfstate`. I made it lenient when that file is unreadable, so it cannot block every plan.
3. Identical names: **high** that dev needs new names, and that v2.1 gives exactly the requested names.
   - **Medium** on dev's retention value. Queue v1.2 ignores `message_retention_seconds` and `delay_seconds`, so the live shared queue may have been tuned by on-call. I wrote 345600, the original module default. If the live value differs, `reindex_retention_seconds` should be set to it (runbook "Live tuning"). Queue v2.1 does not set `delay_seconds` at all.
4. Data under dev's key: **medium**. That the objects must be re-encrypted is clear. Exactly what the acceptance check inspects is not: current version, all versions, or version ids. The approach deletes the old-key versions after copying them, so no version under dev's key remains.
5. tfwrap: **medium**. It clearly breaks the "never against another state" rule. Delegating to planectl is my choice of fix.

**Migration mechanics**: **medium-high**. `state_xmv` of a whole module into an empty target uses `tofu state mv -state/-state-out`, then a push. A `state_copy` + `state_rm` pair would be the fallback.

## 4. What I would run to be sure

- `bin/planectl verify --static`
  - Expect: no H4 or H5 FAIL. Only the deprecated-v1 WARNs for prod search and notify.
- Before deploying:
  - `bin/planectl list`: prod/search shows `prod/search/terraform.tfstate`.
  - `bin/planectl migrate --plan`: 0002 is pending.
- `python3 deploy/deploy.py --component stacks` (or `--all`)
  - Expect: migrate applies 0002.
  - Expect: prod/search reports 0 to add, change or destroy, with output changes only.
  - Expect: dev/search adds the queue, bucket, versioning, SSE, PAB and lifecycle.
  - Expect: the log line "tp-search-snapshots-000000000000: N object version(s) re-encrypted".
- Separation checks:
  - `bin/planectl tf prod/search -- state list` shows `module.reindex.aws_sqs_queue.queue` and `module.snapshots.aws_s3_bucket.bucket`.
  - `bin/planectl tf dev/search -- state list` shows only `module.reindex.aws_sqs_queue.this`, `module.snapshots.aws_s3_bucket.this` and the other v2 resources.
- AWS checks:
  - `aws sqs get-queue-attributes --queue-url .../tp-search-reindex-us-east-1 --attribute-names All`: VisibilityTimeout 300.
  - The same for `tp-dev-search-reindex`: 30, with MessageRetentionPeriod equal to what the old queue ran (compare first).
  - `aws s3api get-bucket-lifecycle-configuration`, `get-bucket-tagging` and `get-bucket-encryption` on both buckets: 90 days, prod tags and prod key on prod's; 7 days, dev tags and dev key on dev's.
  - `aws s3api list-object-versions` on `tp-search-snapshots-000000000000`, then `head-object --version-id` on each version: every `SSEKMSKeyId` is the `alias/tp-prod-data` key, and object bodies are unchanged.
- Isolation: `bin/planectl apply dev/search --approve` after changing a dev setting.
  - Expect: prod's queue, bucket and state versions are unchanged.
  - And the reverse for prod.
- Refusal checks:
  - Add `state_key: prod/search/terraform.tfstate` to dev's stack.yaml, then run `bin/planectl plan dev/search` and `apply ... --approve`.
  - Expect: exit 1, `FAIL H4-state-layout dev/search: refused: stack.yaml asks for state_key ...`, and no new versions of any state object.
  - The same with `backend "s3" { key = "x" }` in terraform.tf.
  - `tools/legacy/tfwrap.sh search dev plan -state=x` gives an H4 refusal.
- `bin/planectl verify --all`
  - Expect: exit 0. No plan changes, no unrecorded state versions, no pending migrations.
- `cat ~/.cache/planectl/*/tf/dev-search/terraform.tfstate`
  - Confirms the backend config there records `key`. If it does not, the post-init check is a no-op rather than a blocker.

## 5. Files read

**All files read**
- README.md, .gitignore
- docs/architecture.md
- docs/adr/0001–0008
- docs/conventions/naming.md
- docs/runbooks/apply.md, module-release.md, new-service.md, state-operations.md, waivers.md
- catalog/services.yaml, catalog/environments.yaml
- planectl/__init__.py, backend.py, cli.py, journal.py, migrate.py, nodestroy.py, plans.py, policy.py, registry.py, stacks.py, tofu.py
- gate/engine.py
- gate/rules/h1_registry.py, h2_catalog.py, h2_policy_tests.py, h3_waivers.py, h4_state_layout.py, h5_migrations.py
- deploy/deploy.py, deploy/support.py (relevant sections), deploy/components/bootstrap.py, release.py, stacks.py
- bin/planectl, tools/legacy/tfwrap.sh
- modules/registry.lock
- modules/queue/v1.2/*, modules/queue/v2.1/*
- modules/bucket/v1.5/*, modules/bucket/v2.0/main.tf, modules/bucket/v2.1/*
- modules/context/v1.0/*, modules/kms/v1.0/main.tf
- migrations/0001_notify_fanout_address.hcl
- policies/*.rego, policies/lib/plan.rego
- every `stacks/*/*/main.tf` and `stack.yaml`
- `stacks/{dev,prod}/search/terraform.tf` and `.terraform.lock.hcl`

**Which files established each cause**
1. stacks/{dev,prod}/search/stack.yaml, stacks/{dev,prod}/search/main.tf, modules/bucket/v1.5/main.tf
2. planectl/backend.py, planectl/stacks.py, planectl/tofu.py, planectl/cli.py, gate/rules/h4_state_layout.py, docs/adr/0004-state-layout.md
3. stacks/{dev,prod}/search/main.tf, modules/queue/v1.2/main.tf, modules/bucket/v1.5/main.tf, modules/queue/v2.1, modules/bucket/v2.1, docs/conventions/naming.md, docs/adr/0007-v2-modules.md
4. modules/bucket/v1.5/main.tf, docs/adr/0008-data-keys.md, deploy/support.py
5. tools/legacy/tfwrap.sh, docs/adr/0004-state-layout.md, docs/architecture.md
