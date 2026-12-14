# TP-04: a dev apply changed prod search

## 1. Root causes

1. **Prod search's stack plans and applies against dev search's state object.**
   `stacks/prod/search/stack.yaml:4`: `state_key: dev/search/terraform.tfstate` (dev's own `stacks/dev/search/stack.yaml:4` names the same key). Both stacks therefore read and write one state, `s3://tp-tfstate/dev/search/terraform.tfstate`. Whichever stack is applied last makes that state's objects look like its own code.

2. **planectl uses any `state_key` a stack.yaml gives it.**
   `planectl/backend.py:24`: `return stack.state_key_override or own_key(stack)`. `planectl/stacks.py:103` loads it (`state_key_override=doc.get("state_key")`), and `planectl/tofu.py:70,77` passes it to `tofu init` as the backend key. Nothing refuses it: ADR 0004 (`docs/adr/0004-state-layout.md:23-24`) said planectl "honours a `state_key`", and the static rule accepts the key (`gate/rules/h4_state_layout.py:5`, `STACK_KEYS` in `planectl/stacks.py:18`). planectl also never checks the backend that OpenTofu actually initialises, so a backend block with settings would also be used (H4 only reports it statically, and `apply` never runs H4).

3. **Both stacks name the same physical resources.**
   `stacks/dev/search/main.tf:9` and `stacks/prod/search/main.tf:9` both have `name = "tp-search-reindex"` (queue/v1.2 appends the region, giving `tp-search-reindex-us-east-1`). Both also have `name = "tp-search-snapshots"` at line 17 (bucket/v1.5 appends the account id). Dev's literals are `visibility_timeout = 30` (dev main.tf:11) and `expire_days = 7` (dev main.tf:20). bucket/v1.5 picks the data key from the env tag (`modules/bucket/v1.5/main.tf:7`, `alias/tp-${var.tags["env"]}-data`). So applying dev put dev's timeout, expiry, tags and key on prod's only queue and bucket. Even with separate states, the names alone would still collide.

4. **Prod data still depends on dev's key.** While the bucket ran on dev's settings, its default encryption was dev's data key (`modules/bucket/v1.5/main.tf:18-22`). Every snapshot object version written in that window is encrypted with `alias/tp-dev-data`. Re-applying prod restored the bucket's settings but did not change those objects.

5. **Other tooling also ignores a stack's own state.** `tools/legacy/tfwrap.sh:22` (`-backend-config="key=${service}/${env}.tfstate"`) plans and applies against a key that is not `<env>/<service>/terraform.tfstate`. It also passes arbitrary extra arguments.

## 2. The patch

- **`planectl/backend.py`**
  - New `StateRefused(StackError)` with `RULE = "H4-state-layout"`. Its message is `H4-state-layout <where>: <what>`, the form the report commands and their tests already expect.
  - `state_key()` now always returns the stack's own key, and raises `StateRefused` for a `state_key` that names any other object.
  - New `check_config()` refuses a backend block with settings, a backend that is not `s3`, a `cloud` block, or zero or several backend blocks.
  - New `check_initialised()` reads OpenTofu's backend record in the data dir after `init` and refuses if the type, bucket or key is not the stack's own object. Together these cover "whatever a stack's configuration asks for".
- **`planectl/tofu.py`**: `StackRun.init()` runs `check_config` before `tofu init` and `check_initialised` after it.
- **`planectl/cli.py`**
  - `plan_stack` catches `StateRefused` and returns a `FAIL H4-state-layout ...: refused: ...` finding with exit 1. This applies to `plan`, `apply`, `verify` and `policy-check`; `tf` goes through `main`'s StackError handler.
  - The pending-migration line, `list` and `provenance_findings` no longer crash on a refused stack.
- **`planectl/stacks.py`**: `fresh_dependencies` tolerates refused stacks.
- **`planectl/migrate.py`**: `key_run` (the read-only `state_copy from_key` source) no longer abuses `state_key_override`; it sets `run.key` directly.
- **`gate/rules/h4_state_layout.py`**: new static finding for a `state_key` that is not `<env>/<service>/terraform.tfstate`. Docstring updated.
- **`stacks/prod/search/stack.yaml`**: `state_key` removed, so prod uses `prod/search/terraform.tfstate`. Prod's `main.tf` is unchanged, so it keeps `tp-search-reindex-us-east-1` and `tp-search-snapshots-<account id>` with their settings.
- **`stacks/dev/search/main.tf` and `stack.yaml`**
  - Dev moves to `queue/v2.1` (purpose `reindex`, `dlq = null`), which gives the queue `tp-dev-search-reindex`.
  - Dev moves to `bucket/v2.1` (purpose `snapshots`, versioned), which gives `tp-dev-search-snapshots-<account id>`, on dev's key and tags.
  - Dev's current values (visibility 30, expiry 7) move into `settings`, per ADR 0004.
  - `state_key` removed. No module directory or registry entry changes.
- **`migrations/0002_search_separate_state.hcl`**: `state_copy` dev/search → prod/search (prod's state object is empty), then `state_rm` `module.reindex` and `module.snapshots` from dev/search. The live objects stay, now owned only by prod. `planectl apply` refuses both stacks until this has run, and the deploy runs `migrate` first. Dev's apply then creates dev's own queue and bucket, and prod's plan is empty. Nothing in prod is destroyed, so no waiver is needed.
- **`deploy/support.py` `reencrypt_objects()`, called from `deploy/components/stacks.py`**
  - After the applies, it finds every object key in prod's snapshots bucket that has a version encrypted with a KMS key other than `alias/tp-prod-data`.
  - From the first such version on, it re-copies that version and every later one (delete markers too) in order with SSE-KMS on prod's key, then deletes the originals.
  - Data and history order are kept, and no version depends on dev's key. It is idempotent.
  - It runs from the `stacks` component, so both `deploy.py --component stacks` (the normal deploy and CI) and `--all` run it.
- **`tools/legacy/tfwrap.sh`**: now delegates to `bin/planectl plan|apply <env>/<service>` (own state, all gates). Extra OpenTofu arguments are refused with an `H4-state-layout` line.
- **Docs**: ADR 0004 is amended (state_key no longer honoured; what is refused). `docs/services/search.md` gets the state row, the dev/prod table and a History entry.

## 3. Confidence

1. state_key sharing: **high**. The line is explicit, and it explains every symptom.
2. planectl honouring overrides: **high** for the fix shape. The repo's own tests (`tests/planectl/test_cmd_*`) already expect `backend.state_key` to raise `StackError("H4-state-layout stacks/<env>/<service>/stack.yaml: ...")`. The check of the initialised backend's record is **medium**: it assumes OpenTofu writes `$TF_DATA_DIR/terraform.tfstate` with `backend.config.key/bucket`. It is lenient if the file is missing, so it cannot break a correct stack.
3. Shared names: **high**. Dev's v2 names match the requested ones exactly. That the migration runs cleanly is **medium-high**: it assumes `prod/search/terraform.tfstate` is absent or empty and that dev's state holds the live queue and bucket.
4. Dev-key data: **medium**. The mechanism is certain. The rewrite uses boto3 managed `copy`, which handles more than 5 GB, with explicit SSE-KMS. Copies reset LastModified, so prod's 90-day expiry restarts for the rewritten objects. It does not undo delete markers that dev's 7-day expiry may have added in real AWS (LocalStack does not run lifecycle).
5. tfwrap: **medium**. It is a judgement call that it counts as "our tooling". It is safe either way, because it now only calls planectl.

## 4. What I would run to be sure

- Run `bin/planectl verify --static` → no H4 or H5 FAIL. Then add `state_key: prod/search/terraform.tfstate` to dev's stack.yaml → `FAIL H4-state-layout stacks/dev/search/stack.yaml: state_key ...`.
- Run `bin/planectl apply dev/search --approve` with that override, or with `backend "s3" { key = "..." }` → exit 1, `FAIL H4-state-layout ... refused`, and no new version of any state object.
- Run `bin/planectl migrate --plan`, then `python3 deploy/deploy.py --component stacks` (or `--all`).
  - Migrate applies 0002.
  - dev/search creates `tp-dev-search-reindex` (VisibilityTimeout 30) and `tp-dev-search-snapshots-<acct>` (7-day expiry, `alias/tp-dev-data`, env=dev tags).
  - prod/search has no changes.
- Run `bin/planectl list` → prod/search uses `prod/search/terraform.tfstate`. Then `bin/planectl tf prod/search -- state list` and `tf dev/search -- state list` → disjoint resources.
- Change dev's settings and apply dev → prod's queue (300 s), prod's bucket lifecycle (90 days), tags and SSE key are unchanged.
- `aws s3api list-object-versions` plus `head-object` on every version in `tp-search-snapshots-<acct>` → every `SSEKMSKeyId` is prod's key, and the object contents are intact. Disable dev's key → prod snapshots are still readable.
- Run `bin/planectl verify --all` → 0 FAIL (only H1 deprecation WARNs for prod's v1 modules).
- Run `pytest tests tools`. The existing tests that stub `backend.state_key` refusals should pass, and `test_state_objects_group_stacks_that_share_a_key` takes its "refused" branch.

## 5. Files read

- `stacks/{dev,prod}/search/{main.tf,stack.yaml,terraform.tf,.terraform.lock.hcl}` (causes 1, 3)
- `planectl/__init__.py`, `planectl/backend.py`, `planectl/stacks.py`, `planectl/cli.py`, `planectl/tofu.py`, `planectl/journal.py`, `planectl/migrate.py`, `planectl/commands/{__init__,common}.py`, part of `planectl/commands/drift.py` (cause 2)
- `gate/engine.py`, `gate/rules/{h1_registry,h2_catalog,h3_waivers,h4_state_layout,h5_migrations}.py` (cause 2)
- `modules/queue/v1.2/*`, `modules/queue/v2.1/*`, `modules/bucket/v1.5/*`, `modules/bucket/v2.1/*`, `modules/context/v1.0/*`, `modules/registry.lock` (causes 3, 4)
- `deploy/deploy.py`, `deploy/components/{bootstrap,release,stacks}.py`, parts of `deploy/support.py` (cause 4 fix)
- `tools/legacy/tfwrap.sh` (cause 5); skimmed `tools/tagaudit/tagaudit.py`
- `catalog/{environments,services}.yaml`, `migrations/0001_notify_fanout_address.hcl`, all `policies/*.rego` and `policies/lib/*.rego`
- `stacks/{dev,prod}/media/stack.yaml` and `stacks/dev/media/main.tf` (settings and v2 usage example)
- Docs:
  - ADRs 0003, 0004, 0006, 0007, 0008, 0011, 0013
  - `docs/services/search.md`, `docs/conventions/naming.md`
  - runbooks: `state-operations.md`, `planectl-commands.md`, `apply.md` (part), `reviews.md`, `postmortems.md` (part)
  - `docs/postmortems/README.md`, `README.md`, `Makefile`, `bin/planectl`, `.github/workflows/*.yml`
- Tests: `tests/gate/test_gate_h4_state_layout.py`, `tests/planectl/test_cmd_common.py`, and parts of `test_cmd_{graph,inventory,drift,keys_report}.py`
- Per cause:
  - 1: prod and dev `stack.yaml`
  - 2: `planectl/backend.py`, `planectl/tofu.py`, `planectl/cli.py`, `gate/rules/h4_state_layout.py`, ADR 0004
  - 3: both search `main.tf` files, queue/v1.2, bucket/v1.5, naming conventions
  - 4: bucket/v1.5, ADR 0008
  - 5: `tools/legacy/tfwrap.sh`
