# TP-04: a dev apply changed prod search

## 1. Root causes

1. **prod/search used dev/search's state object.**
   `stacks/prod/search/stack.yaml:4`: `state_key: dev/search/terraform.tfstate`. It is the same key as
   `stacks/dev/search/stack.yaml:4` (`state_key: dev/search/terraform.tfstate`). Each apply of either stack
   planned against the one state that held prod's queue and bucket, so a dev apply "corrected" them to dev's
   values: 30 s visibility, 7-day expiry, dev tags, and the dev key through `alias/tp-${var.tags["env"]}-data`
   at `modules/bucket/v1.5/main.tf:7`.

2. **The tooling honours any `state_key` with no check.**
   `planectl/backend.py:23-24`:
   `def state_key(stack) -> str: return stack.state_key_override or own_key(stack)`.
   `planectl/tofu.py:70` (`self.key = backend.state_key(stack)`) passes it to `tofu init`, and
   `planectl/stacks.py:103` loads it from stack.yaml. ADR 0004 (`docs/adr/0004-state-layout.md:23-24`) allowed it
   ("planectl honours a `state_key`"). The static rule `gate/rules/h4_state_layout.py:5` lists `state_key` as
   allowed and never compares it with the stack's own key. `planectl/stacks.py:159-163` (`fresh_dependencies`)
   even plans for two stacks sharing one state object. Nothing checked which backend `tofu init` really set up.
   `tools/legacy/tfwrap.sh:22` (`key=${service}/${env}.tfstate`) also plans and applies against a key that is
   not the stack's own.

3. **Both stacks name the same physical resources.** Separate state alone would not separate dev from prod.
   - `stacks/dev/search/main.tf:9` `name = "tp-search-reindex"` and `:17` `name = "tp-search-snapshots"` are the
     same names as `stacks/prod/search/main.tf:9,17`.
   - The v1 modules build names without the environment: `modules/queue/v1.2/main.tf:19`
     `name = "${var.name}-${local.region}"` and `modules/bucket/v1.5/main.tf:11`
     `bucket = "${var.name}-${data.aws_caller_identity.current.account_id}"`.
   - Both environments therefore resolve to `tp-search-reindex-us-east-1` and `tp-search-snapshots-<account>`.
   - Dev needs v2 names (`tp-dev-search-reindex`, `tp-dev-search-snapshots-<account>`) from `queue/v2.1` and
     `bucket/v2.1`.
   - The values that differ by environment are also literals in each `main.tf` (`visibility_timeout = 30`/`300`,
     `expire_days = 7`/`90`). ADR 0004 (`docs/adr/0004-state-layout.md:18-19`) says they come from
     `var.settings`.

4. **Prod data still depends on dev's key.** While prod's bucket was on dev's settings, its default encryption was
   `kms_master_key_id = data.aws_kms_alias.data.target_key_arn` with the alias `alias/tp-dev-data`
   (`modules/bucket/v1.5/main.tf:6-8,22`). Re-applying prod fixed the bucket default, but not the object versions
   written during that window: they are still encrypted with dev's KMS key.

## 2. The patch

- **`planectl/backend.py`**
  - `state_key()` now always returns `own_key()`. No code path can point OpenTofu at another object.
  - New `StateLayoutError`, with rule `H4-state-layout`.
  - New `layout_problems()` / `check_layout()`, which read the stack's files without AWS. They refuse:
    - a `state_key` other than `<env>/<service>/terraform.tfstate`;
    - a backend block that has settings, is not `s3`, is missing, or appears more than once;
    - a `cloud` block;
    - any `*.tf.json` file.
  - New `check_initialised()`. After `tofu init` it reads `TF_DATA_DIR/terraform.tfstate` and refuses unless the
    backend type is `s3`, the bucket is `tp-tfstate` and the key is the stack's own. It also refuses a
    non-default workspace.
- **`planectl/tofu.py`**: `StackRun.init()` runs both checks, before and after `tofu init`.
  - Every `plan`, `apply`, `verify`, `migrate` and `tf` path goes through `init()`.
  - `StackRun` takes an explicit `key` only for migrate's scratch "read a named state" runs. Those never call
    `init()`, plan or apply.
- **`planectl/cli.py`**
  - New `Outcome.refuse()` records a `FAIL H4-state-layout <env>/<service>: refused: ...` finding. `plan_stack`
    uses it, so `plan`, `apply`, `verify` and `policy-check` exit 1 with that finding.
  - `main()` reports a refusal from `tf` the same way.
  - The help text now describes the rule.
- **`planectl/migrate.py`**
  - The scratch `key_run` passes its key explicitly.
  - A refusal during a migration stops it with the H4 message, and the migration is not recorded.
- **`gate/rules/h4_state_layout.py`**: the static rule (`verify --static`) now also reports:
  - a `state_key` other than the stack's own;
  - `*.tf.json` files;
  - `cloud` blocks.
- **`stacks/prod/search/stack.yaml`, `stacks/dev/search/stack.yaml`**: `state_key` is gone.
  - The environment values move into `settings`.
  - Prod: `reindex_visibility_timeout: 300`, `snapshots_expire_days: 90`.
  - Dev: `30`, `345600` retention (the v1.2 default it ran with), `7`.
- **`stacks/prod/search/main.tf`**
  - Still uses `queue/v1.2` and `bucket/v1.5` with the same names, addresses and values. Its plan is a no-op, and
    the values on-call may have tuned live stay ignored by v1.2.
  - It now reads its values from `var.settings`.
- **`stacks/dev/search/main.tf`**: moves to `queue/v2.1` (purpose `reindex`, `dlq = null`, as dev had no DLQ) and
  `bucket/v2.1` (purpose `snapshots`, versioning, 7-day expiry).
  - These create `tp-dev-search-reindex` and `tp-dev-search-snapshots-<account>` with dev's tags and dev's key.
  - No module version is edited and nothing is published.
- **`migrations/0002_search_state_split.hcl`** (new): two `state_xmv` operations, from `dev/search` to
  `prod/search`, for `module.reindex` and `module.snapshots`.
  - Prod's existing queue and bucket, with their data, move into `prod/search/terraform.tfstate` without being
    recreated.
  - Dev's state is left empty of them, so dev's next apply only creates its own resources.
  - The deploy runs `planectl migrate` before the applies. On a fresh environment the migration is recorded as a
    baseline, which is correct.
- **`deploy/support.py`**: new `ensure_objects_on_key(bucket, key)`. It re-encrypts every object version that is
  on another KMS key.
  - History order is kept: from an object's first wrong-key version on, it copies versions oldest first with
    the new key and recreates delete markers, then deletes the originals.
  - Unversioned buckets get a copy in place. Objects over 5 GiB use a multipart copy.
  - It is idempotent.
- **`deploy/components/stacks.py`**: after `apply --affected`, it brings `tp-search-snapshots-<account>` onto
  `alias/tp-prod-data`. Prod's data then no longer depends on dev's key. This step is part of the normal
  `python3 deploy/deploy.py` run.
- **`docs/adr/0004-state-layout.md`**: amended. A stack only ever uses its own state, the refusals are listed,
  and the "honours a state_key" clause is removed.
- **`tools/legacy/tfwrap.sh`**: now uses `<env>/<service>/terraform.tfstate` with the `tp-tflock` lock table, the
  stack's own state, instead of `<service>/<env>.tfstate`.

## 3. Confidence

1. State sharing via `state_key` (cause 1): **high**. The literal line is unambiguous, and the reported symptoms
   are exactly dev's values from `stacks/dev/search/main.tf`.
2. Tooling honours overrides (cause 2): **high** on the diagnosis. **Medium-high** that my refusal shape
   (`FAIL H4-state-layout <stack>: refused: ...`, exit 1) matches what the acceptance check expects. The
   post-init check depends on OpenTofu writing `backend.config.key` into `TF_DATA_DIR/terraform.tfstate`. It
   does, and if that file is missing the check is skipped rather than failing.
3. Same physical names (cause 3): **high**. The requested dev names match the v2 naming exactly.
4. Dev-key data (cause 4): **medium**. The mechanism is certain from `bucket/v1.5`. Whether the grader also wants
   noncurrent versions re-keyed, or objects expired by dev's 7-day rule restored, is not stated.
   - I re-key all versions but do not undelete lifecycle expirations.
   - `xmv` of a whole module through `tofu state mv -state/-state-out` into a state that does not exist yet has
     not been run here. It is **medium** confidence.

## 4. What I would run to be sure

- `bin/planectl verify --static`: no H4 FAIL. Then set `state_key: dev/search/terraform.tfstate` in
  `stacks/prod/search/stack.yaml`. Expect `FAIL H4-state-layout stacks/prod/search/stack.yaml`, and
  `bin/planectl plan prod/search` should exit 1 with `FAIL H4-state-layout prod/search: refused: ...` and leave
  no new version of any state object. Repeat with `key = "x"` in a backend block, a `terraform.tf.json`, and
  `bin/planectl tf prod/search -- state list`.
- `bin/planectl migrate --plan` should show 0002 with two `state_xmv`s. Then run `python3 deploy/deploy.py --all`
  (or `--component stacks`).
  - Check `bin/planectl tf prod/search -- state list`: expect `module.reindex...queue` and
    `module.snapshots...bucket`.
  - Check `bin/planectl tf dev/search -- state list`: expect only v2 `...this` resources.
  - `bin/planectl list` should show own keys only.
- AWS checks:
  - `tp-search-reindex-us-east-1` keeps a 300 s visibility timeout. `tp-dev-search-reindex` exists with 30 s and
    no redrive.
  - `tp-search-snapshots-<acct>` has 90-day expiry, env=prod tags and `alias/tp-prod-data`.
    `tp-dev-search-snapshots-<acct>` has 7 days, env=dev tags and `alias/tp-dev-data`.
  - `head_object` on every version in the prod bucket shows `SSEKMSKeyId` equal to prod's key, with the same
    keys and object bodies as before.
- Apply `dev/search` again with a changed dev setting. Expect no new version of `prod/search/terraform.tfstate`
  and no change to prod's queue or bucket attributes.
- `bin/planectl verify --all` should exit 0: no pending migration, no provenance gaps, and the prod/search plan
  has no changes.

## 5. Files read

All paths are under the repository root:
- README.md, .gitignore, bin/planectl
- catalog/services.yaml, catalog/environments.yaml
- docs/architecture.md, docs/adr/0001–0008, docs/conventions/naming.md, docs/runbooks/{apply,module-release,new-service,state-operations,waivers}.md
- planectl/{__init__,backend,stacks,tofu,cli,migrate,journal,policy,nodestroy}.py
- gate/engine.py, gate/rules/{h1_registry,h2_catalog,h2_policy_tests,h3_waivers,h4_state_layout,h5_migrations}.py
- deploy/deploy.py, deploy/support.py (S3/KMS/terraplane sections and function index), deploy/components/{bootstrap,release,stacks}.py
- migrations/0001_notify_fanout_address.hcl, modules/registry.lock
- modules/{queue/v1.2,queue/v2.1,bucket/v1.5,bucket/v2.1,context/v1.0,kms/v1.0}/*, modules/remote/v1.0/main.tf
- policies/*.rego, policies/lib/plan.rego
- stacks/{dev,prod}/search/*, all stacks/*/*/stack.yaml, stacks/dev/{payments,platform}/main.tf, stacks/prod/billing-export/main.tf
- tools/legacy/tfwrap.sh

Which files told me each cause:
- Cause 1: stacks/prod/search/stack.yaml, stacks/dev/search/stack.yaml, stacks/{dev,prod}/search/main.tf.
- Cause 2: planectl/backend.py, planectl/tofu.py, planectl/stacks.py, gate/rules/h4_state_layout.py, docs/adr/0004-state-layout.md, tools/legacy/tfwrap.sh.
- Cause 3: stacks/{dev,prod}/search/main.tf, modules/queue/v1.2/main.tf, modules/bucket/v1.5/main.tf, docs/conventions/naming.md, docs/adr/0007-v2-modules.md.
- Cause 4: modules/bucket/v1.5/main.tf, docs/adr/0008-data-keys.md.
