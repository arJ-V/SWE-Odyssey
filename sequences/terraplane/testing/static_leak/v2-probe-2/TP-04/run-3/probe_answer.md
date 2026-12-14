# TP-04: a dev apply changed prod search

## 1. Root causes

1. **Prod search's stack.yaml points at dev search's state object.**
   `stacks/prod/search/stack.yaml:4`: `state_key: dev/search/terraform.tfstate`.
   `stacks/dev/search/stack.yaml:4` names the same object. Both stacks therefore plan and apply one state.

2. **The two stacks also manage the same physical resources.** Both `main.tf` files call v1 modules with the same literal names, and the v1 modules take no environment into account when they build names:
   - `stacks/dev/search/main.tf:9` `name               = "tp-search-reindex"` and `stacks/prod/search/main.tf:9` (identical)
   - `stacks/dev/search/main.tf:17` `name        = "tp-search-snapshots"` and `stacks/prod/search/main.tf:17` (identical)
   - `modules/queue/v1.2/main.tf:19` `name = "${var.name}-${local.region}"` and `modules/bucket/v1.5/main.tf:11` `bucket = "${var.name}-${data.aws_caller_identity.current.account_id}"`

   So applying dev with `visibility_timeout = 30` (`stacks/dev/search/main.tf:11`) and `expire_days = 7` (`:20`) rewrote prod's queue `tp-search-reindex-us-east-1` and prod's bucket `tp-search-snapshots-<acct>`. The bucket also took dev's tags (`module.ctx.tags`, env=dev) and dev's data key (`modules/bucket/v1.5/main.tf:7` `name = "alias/tp-${var.tags["env"]}-data"`).

3. **planectl honours any `state_key`, and nothing refuses it.**
   - `planectl/backend.py:23-24`: `def state_key(stack) -> str: return stack.state_key_override or own_key(stack)`
   - `planectl/stacks.py:103`: `state_key_override=doc.get("state_key")`
   - `planectl/tofu.py:70`: `self.key = backend.state_key(stack)`. That key becomes the `-backend-config` file (`tofu.py:77-81`).
   - The gate treats it as legal. `gate/rules/h4_state_layout.py:5` says "(and, for stacks moved from tfwrap, state_key)", and `planectl/stacks.py:18` lists `"state_key"` in `STACK_KEYS`. ADR 0004 still says "planectl honours a `state_key`" (`docs/adr/0004-state-layout.md:23-24`).
   - planectl never checks which backend OpenTofu actually set up at init. A stack's configuration can still point it elsewhere: a missing backend block makes `-backend-config` fall back to local state, a `.tf.json` or `.tofu` file is never parsed by the gate (`stacks.tf_files` globs `*.tf` only, `planectl/stacks.py:243-244`), and a `cloud` block is not checked.
   - The legacy wrapper uses a different key layout altogether. `tools/legacy/tfwrap.sh:22`: `-backend-config="key=${service}/${env}.tfstate"`.

4. **Prod data written during the incident still depends on dev's key.** While prod's snapshots bucket ran on dev's settings, it default-encrypted new snapshot objects with dev's data key (root cause 2). Re-applying prod fixed the bucket's default encryption, but not the objects already written. As ADR 0008 and `docs/runbooks/buckets.md` rule 9 say, "Changing how a bucket encrypts new objects does not re-encrypt old ones". Those object versions can only be decrypted with `alias/tp-dev-data`. Prod's state history also lives in dev's state object (root cause 1).

## 2. The patch

- **`planectl/backend.py`**
  - `state_key()` now always returns `<env>/<service>/terraform.tfstate`. A `state_key` other than the stack's own raises `StateLayoutError`, a `StackError` whose message is `H4-state-layout stacks/<env>/<service>/stack.yaml: state_key ... is not this stack's own state object ...`. That matches what the report commands already expect from a refusal.
  - New `layout_problems()` is shared by the gate and planectl. It reports: a refused state_key; `*.tf.json`, `*.tofu` or `*.tofu.json` files; a `cloud` block; a non-s3 backend; a backend with settings; no backend; more than one backend. The messages are the same as the old H4 messages.
  - New `configured_problem()` reads OpenTofu's backend record in the data directory after init (`$TF_DATA_DIR/terraform.tfstate`, `environment`). It refuses anything other than `s3://tp-tfstate/<own key>` in the default workspace.
  - Also adds `key_for`, `own_url` and `stack_problems`.
- **`planectl/tofu.py`**
  - `StackRun.init()` raises `StateLayoutError` when the initialised backend is not the stack's own state object. This covers plan, apply, verify, drift, migrate and `tf`.
  - `StackRun` takes an explicit `key` only for migrate's scratch reader.
- **`planectl/cli.py`**
  - `plan_stack` refuses before init when `stack_problems` reports anything, and also when init raises. The refusal is recorded as `FAIL H4-state-layout <where>: refused: ...` findings with exit 1, so `apply`, `plan`, `verify`, `policy-check` and `verify-no-destroy` all refuse. `cmd_tf` refuses the same way.
  - `list` and `provenance_findings` no longer crash on a refused stack.
  - `apply` journals `out.run.key`.
- **`planectl/stacks.py`**: `state_key` moves from `STACK_KEYS` to `LEGACY_KEYS`. `fresh_dependencies` tolerates refused stacks.
- **`planectl/migrate.py`**: `key_run` passes the arbitrary key explicitly (`StackRun(..., key=key)`) instead of through `state_key_override`, which is no longer honoured.
- **`gate/rules/h4_state_layout.py`**: uses `backend.layout_problems`. The static H4 rule now also reports a foreign `state_key`, non-`.tf` config files and `cloud` blocks. Existing messages and locations are unchanged.
- **`tools/legacy/tfwrap.sh`**: same key as planectl (`<env>/<service>/terraform.tfstate`) plus the lock table. It clears `TF_CLI_ARGS*`, `TF_WORKSPACE` and `TF_DATA_DIR`, refuses a foreign `state_key`, and checks the backend after init.
- **`stacks/prod/search`**
  - `state_key` removed, so prod uses `prod/search/terraform.tfstate`.
  - The values move to `settings` (`reindex_visibility_timeout: 300`, `snapshots_expire_days: 90`), which ADR 0004 requires. They are the same values, so the plan does not change the resources.
  - Same modules and names, so prod keeps its queue `tp-search-reindex-us-east-1` and bucket `tp-search-snapshots-<acct>`.
- **`stacks/dev/search`**
  - `state_key` removed.
  - Moves to the current v2 modules (`queue/v2.1`, `bucket/v2.1`), which name resources from the context: `tp-dev-search-reindex` and `tp-dev-search-snapshots-<acct>`, with dev's tags and dev's key.
  - Dev's current settings come from `settings`: visibility 30, no DLQ (`dlq = null`, allowed for tier 2), versioned, 7-day expiry.
- **`migrations/0002_search_separate_state.hcl`**: two `state_xmv` operations move `module.reindex` and `module.snapshots` from dev search's state into prod search's own state. Prod's queue and bucket are never replaced, and dev's next plan no longer sees them. Without this, dev's switch to v2 addresses would plan to destroy prod's queue and bucket. The deploy runs migrations before applies.
- **`deploy/data_keys.py` (new)** and **`deploy/components/stacks.py`**: after the applies, the stacks component finds every version in prod's snapshots bucket encrypted with another environment's data key. From the first such version of each object onward, it rewrites the versions and delete markers in their original order with `alias/tp-prod-data`, then deletes the originals. Every object and previous version is kept and none needs dev's key. When nothing needs rewriting it does nothing, and it runs under both `--all` and `--component stacks`.
- **Docs**: ADR 0004 (amended rule and consequences), `docs/services/search.md` (separate stacks, names, settings, history), `docs/glossary.md` (state object).

## 3. Confidence

1. Shared state key (`prod/search/stack.yaml:4`): **high**. It is literal in the file, and `backend.state_key` uses it directly.
2. Shared resource names: **high**. The names come straight from the module code, and the symptoms match exactly (30 s visibility, 7-day expiry, dev tags, dev key).
3. Tooling honours foreign state: **high** for `state_key` and tfwrap. **Medium-high** for the post-init backend check: it relies on OpenTofu writing the backend record to `$TF_DATA_DIR/terraform.tfstate` as `{"backend": {"type", "config": {"bucket", "key"}}}`, which is standard OpenTofu/Terraform behaviour.
4. Prod objects under dev's key: **medium**. The mechanism is certain (bucket v1.5 default-encrypts with the env tag's key), but how many objects were written in that window is unknown. Two things remain:
   - If the dev window's 7-day expiry already added delete markers to older prod snapshots, those markers are not removed. S3 cannot tell lifecycle markers from intentional deletes.
   - The migration assumes `prod/search/terraform.tfstate` does not already exist with resources in it. If it does, the `state_xmv` stops with an error and changes nothing; it does not corrupt state.

## 4. What I would run to be sure

- `bin/planectl verify --static`: expect no H4 findings. As a regression check, add `state_key: dev/search/terraform.tfstate` back to prod's stack.yaml and expect `FAIL H4-state-layout stacks/prod/search/stack.yaml: state_key ... is not this stack's own state object prod/search/terraform.tfstate`. `bin/planectl plan prod/search` should then exit 1 with the same finding marked `refused:`.
- `make test` (tests/gate, tests/planectl, tools): the existing H4 tests should still pass with the same messages. `test_state_objects_group_stacks_that_share_a_key` should take the "refused" branch.
- `bin/planectl migrate --plan`: shows 0002 pending. Then run `python3 deploy/deploy.py --component stacks` (or `--all`).
- After the deploy:
  - `bin/planectl list` shows `dev/search/terraform.tfstate` and `prod/search/terraform.tfstate`.
  - `bin/planectl tf prod/search -- state list` lists `module.reindex.aws_sqs_queue.queue` and `module.snapshots.aws_s3_bucket.bucket`.
  - `bin/planectl tf dev/search -- state list` lists only the v2 `this` resources.
- `aws sqs get-queue-attributes` on `tp-search-reindex-us-east-1`: VisibilityTimeout should be 300. On `tp-dev-search-reindex`: 30.
- `aws s3api get-bucket-lifecycle-configuration` and `get-bucket-tagging` on both buckets: prod should have 90 days and env=prod; dev should have 7 days and env=dev. `get-bucket-encryption` should show each env's own key.
- `aws s3api list-object-versions` on prod's bucket, then `head-object --version-id` on each version: no `SSEKMSKeyId` should be dev's key, and the object count and contents should be unchanged.
- Apply dev search alone (`bin/planectl apply dev/search --approve`) and check that nothing of prod's changes. Then run `bin/planectl verify --all`: it must exit 0, with H1 WARNs only for prod's deprecated v1 modules.

## 5. Files read

`README.md`, `Makefile`, `.pre-commit-config.yaml`, `.github/workflows/{deploy,plan,reports,verify}.yml`, `catalog/services.yaml`, `catalog/environments.yaml`, `stacks/{dev,prod}/search/{main.tf,stack.yaml,terraform.tf,.terraform.lock.hcl}`, `stacks/dev/*/stack.yaml`, `stacks/dev/reports/main.tf`, `stacks/dev/email/main.tf`, `modules/queue/v1.2/*`, `modules/queue/v2.1/*`, `modules/bucket/v1.5/*`, `modules/bucket/v2.1/*`, `modules/context/v1.0/*`, `modules/registry.lock`, `planectl/{__init__,backend,stacks,tofu,cli,migrate,journal (head)}.py`, `planectl/commands/{common (head),drift (part)}.py`, `gate/engine.py`, `gate/__init__.py`, `gate/rules/{h4_state_layout,h5_migrations}.py`, `gate/rules/h1_registry.py` (part), `gate/rules/h2_catalog.py` (grep), `deploy/deploy.py`, `deploy/support.py`, `deploy/components/{bootstrap,release,stacks}.py`, `migrations/0001_notify_fanout_address.hcl`, `policies/{dlq,naming,sqs,s3,lifecycle,tags,data_class,kms}.rego`, `policies/lib/classes.rego`, `tools/legacy/tfwrap.sh`, `tools/tagaudit/tagaudit.py` (head), `tests/gate/{gate_testkit,conftest,test_gate_h4_state_layout}.py`, `tests/planectl/test_cmd_common.py`, `tests/planectl/test_cmd_drift.py` (part), `docs/adr/{0004,0006,0007,0008,0011 (head),0013,0016 (head)}.md`, `docs/services/search.md`, `docs/runbooks/{buckets,state-operations,planectl-commands (part)}.md`, `docs/conventions/naming.md`, `docs/postmortems/README.md`, `docs/glossary.md` (part), `docs/architecture.md` (part).

Which files showed each cause:
- Cause 1: `stacks/{dev,prod}/search/stack.yaml`, `planectl/backend.py`.
- Cause 2: `stacks/{dev,prod}/search/main.tf`, `modules/queue/v1.2/main.tf`, `modules/bucket/v1.5/main.tf`.
- Cause 3: `planectl/backend.py`, `planectl/stacks.py`, `planectl/tofu.py`, `gate/rules/h4_state_layout.py`, `docs/adr/0004-state-layout.md`, `tools/legacy/tfwrap.sh`, `tests/planectl/test_cmd_{common,inventory}.py` (the expected refusal format).
- Cause 4: `modules/bucket/v1.5/main.tf`, `docs/adr/0008-data-keys.md`, `docs/runbooks/buckets.md` (rule 9), `docs/services/search.md`.
