# TP-05: staging that runs prod's code

## 1. Root causes

1. **Staging is not an environment, and none of the four services lists it.** As a result, the context module's preconditions fail any `stacks/staging/*` plan, and `H2-catalog` refuses the stacks.
   - `catalog/environments.yaml:5-9`: `environments:` / `- name: dev` / `- name: prod` (no `staging`).
   - `catalog/services.yaml:13,18,23,28`: `environments: [dev, prod]` for platform, payments, notify and search.
   - `modules/context/v1.0/outputs.tf:39-47`: the preconditions `known_env` and `listed`.
   - `gate/rules/h2_catalog.py:69-73`.

2. **Prod notify's code hard-codes prod's names.** A byte-identical staging copy would therefore point at prod's own objects instead of creating its own. SNS `CreateTopic` and SQS `CreateQueue` are idempotent by name, so staging would quietly adopt prod's fan-out topic and outbound queues, re-tag them `env=staging` and subscribe them. That breaks "shares nothing with prod".
   - `stacks/prod/notify/main.tf:9`: `name   = "tp-prod-notify-fanout"`
   - `stacks/prod/notify/main.tf:15`: `name                = "tp-prod-notify-outbound"`
   - Neither name comes from `var.env` or `var.settings`. ADR 0004 (`docs/adr/0004-state-layout.md:18-19`) requires per-environment values to come from `var.settings`, not from literals.

3. **Prod search's code hard-codes names that carry no environment, and its values are literals.** A copy would make staging point at prod's reindex queue and snapshots bucket. Worse, `bucket/v1.5` picks its KMS key from the `env` tag (`modules/bucket/v1.5/main.tf:6-8`, `name = "alias/tp-${var.tags["env"]}-data"`). Staging's apply would therefore move prod's snapshots bucket onto staging's key. That is the same thing that already happened with dev, described in `deploy/components/search_snapshots.py:3-6` and ADR 0004 line 26.
   - `stacks/prod/search/main.tf:9`: `name               = "tp-search-reindex"`
   - `stacks/prod/search/main.tf:11`: `visibility_timeout = 300`
   - `stacks/prod/search/main.tf:17`: `name        = "tp-search-snapshots"`
   - `stacks/prod/search/main.tf:20`: `expire_days = 90`

4. **The release pipeline only writes the markers of dev and prod.** Staging's `/tp/staging/platform/release` would keep the platform stack's placeholder `unset`. That breaks ADR 0015's "one parameter per environment … the `release` deploy component writes the release it ships to every environment's parameter".
   - `deploy/components/release.py:13`: `for env in ("dev", "prod"):`

5. **Some of prod's values are not in its code.** `docs/runbooks/apply.md:36-47` ("Live tuning") says: "A change that copies such a resource keeps what runs today, not the code's default, and writes it into the copy's settings." The values affected are:
   - `modules/queue/v1.2/main.tf:31`: `ignore_changes = [message_retention_seconds, delay_seconds, redrive_policy]`. This covers prod's notify outbound queue and its dead-letter receive count, and prod's search reindex queue.
   - `modules/queue/v1.2/main.tf:43`: `ignore_changes = [filter_policy]`, on notify's subscription.
   - `modules/table/v2.0/main.tf:24`: `ignore_changes = [deletion_protection_enabled, point_in_time_recovery]`, on payments' ledger table.
   - To be "configured as prod's run today", staging's retention and receive-count values have to come from settings, so prod's `main.tf` (which staging copies) has to read them from `var.settings`.
   - I could not read the live values: there is no running system, and nothing in the repository records them. This is the weakest part of the patch (see sections 3 and 4).

6. **A rule conflict the request forces (flagged, not "fixed").** Prod's notify and search stacks call the deprecated v1 family (`topic/v1.2`, `queue/v1.2`, `bucket/v1.5`).
   - ADR 0013 (`docs/adr/0013-module-version-lifecycle.md:28-31`) says "a stack that does not call the family yet does not start to, and review refuses such a call."
   - A byte-identical staging stack necessarily starts calling v1. The gate only reports this as `WARN H1-registry` lines.
   - Avoiding it would mean either moving prod off v1, or publishing a v2 version that takes legacy names. Moving prod is forbidden: "prod must not change", and the queue and bucket names would change, which means recreating them (ADR 0003, ADR 0007). The v2-with-names option contradicts ADR 0007 ("v2 modules … take no names"), and "no published module version may change" rules out un-deprecating v1.
   - Review has to accept these v1 calls in staging as the price of "byte-identical to prod".

## 2. The patch

- **`catalog/environments.yaml`**: adds `staging` (`protected: false`) between `dev` and `prod`. Apply order becomes dev, then staging, then prod (`planectl/stacks.py:121-143`).
- **`catalog/services.yaml`**: platform, payments, notify and search now list `[dev, staging, prod]`.
- **`stacks/prod/notify/main.tf`**:
  - The names become `"${module.ctx.name_prefix}-fanout"` and `"${module.ctx.name_prefix}-outbound"`. In prod these evaluate to exactly the strings used today, so prod's plan is unchanged.
  - Adds `retention_seconds` and `max_receive_count` from `var.settings`. `queue/v1.2` ignores both after creation, so prod's plan is still a no-op.
- **`stacks/prod/notify/stack.yaml`**: settings `outbound_retention_seconds: 345600` and `outbound_max_receive_count: 5`.
- **`stacks/prod/search/main.tf`**: the names, visibility timeout, retention and expiry now come from `var.settings`. Module addresses are unchanged.
- **`stacks/prod/search/stack.yaml`**: settings for these, holding today's names (`tp-search-reindex`, `tp-search-snapshots`) and values (300, 345600, 90). Prod's plan is a no-op: same names and values, and retention is ignored.
- **`stacks/staging/{platform,payments,notify,search}/`** (new):
  - `main.tf`, `terraform.tf` and `.terraform.lock.hcl` are byte-identical to prod's (to prod's new `main.tf` for notify and search).
  - `stack.yaml` holds `env: staging` and prod's settings, with staging's own search names (`tp-staging-search-reindex`, `tp-staging-search-snapshots`).
  - What staging ends up with:

    | Stack | Objects |
    |---|---|
    | platform | `alias/tp-staging-data` (rotating key), `tp-staging-platform-alerts`, `/tp/staging/platform/release` |
    | payments | `tp-staging-payments-{events,events-dlq,ledger,worker}`, and `tp-staging-payments-statements-<acct>` on the staging key. The worker gets prod's grants on these staging objects, including `kms:Decrypt`/`GenerateDataKey` on the staging key through `module.statements.kms_key_arn`. |
    | notify | `tp-staging-notify-fanout`, `tp-staging-notify-outbound-us-east-1` with its `-dlq-…` |
    | search | `tp-staging-search-reindex-us-east-1`, and `tp-staging-search-snapshots-<acct>` on the staging key |

  - Nothing names a dev or prod object, and there are no remote reads.
- **`deploy/components/release.py`**: writes the marker for every environment in `catalog/environments.yaml` that has a platform stack, in catalog order, instead of the hard-coded `("dev", "prod")`. It uses `yaml` (pyyaml is already a planectl dependency, `.github/workflows/deploy.yml`) and `support.REPO`.
- **Docs**: `docs/architecture.md`, `docs/runbooks/apply.md` (apply order), `docs/services/README.md`, and the platform, payments, notify and search pages. These now cover staging's stacks, the new settings and the "staging's `main.tf` is prod's" rule. Stale module versions on the pages are also corrected (notify said `topic/v1.1`, the code is v1.2; search said `bucket/v1.4`, the code is v1.5).
- **What the deploy does with it**: catalog and environment changes make every stack affected (`planectl/stacks.py:324`). Dev and prod plan with no changes. Staging's platform applies first, then payments, notify and search. `release` then writes all three markers. Staging is unprotected, so no waiver is involved, and no module directory or `registry.lock` entry is touched.

## 3. Confidence

| Cause | Confidence | Why |
|---|---|---|
| 1 (catalog) | high | The preconditions and H2 are explicit. |
| 2 (notify names) | high | The literals are visible. The ctx expression gives the identical string in prod, so prod's plan stays empty. |
| 3 (search names, key) | high | The literals are visible, and the v1.5 alias-by-env-tag behaviour is in code and in `search_snapshots.py`'s history. |
| 4 (release marker) | high | The hard-coded tuple is visible. |
| 5 (live-tuned values) | **low** for the numbers, high that the plumbing is needed | I used the code's current values (queue/v1.2 defaults 345600 and 5). If on-call tuned prod's outbound or reindex retention, or the outbound receive count, staging's settings, and prod's settings that record them, must be changed to what actually runs. `delay_seconds`, the subscription `filter_policy` and the ledger's PITR / deletion protection cannot be set through the current module versions at all. |
| 6 (ADR 0013 conflict) | high that it exists | Only a WARN in the gate. |
| Patch mechanics | medium-high | Hunks were checked against the files by hand. `tofu`, `conftest` and `git apply --check` were not run. |

## 4. What I would run to be sure

- **Before merging, read prod's live values** and write them into both `stacks/prod/*/stack.yaml` and `stacks/staging/*/stack.yaml`:

  ```
  aws sqs get-queue-attributes --queue-url $(aws sqs get-queue-url --queue-name tp-prod-notify-outbound-us-east-1 --query QueueUrl --output text) --attribute-names MessageRetentionPeriod DelaySeconds RedrivePolicy VisibilityTimeout
  ```

  Run the same for `tp-search-reindex-us-east-1`. Then:
  - `aws sns get-subscription-attributes` on the outbound queue's subscription, to see whether a `FilterPolicy` is set.
  - `aws dynamodb describe-table` and `describe-continuous-backups` on `tp-prod-payments-ledger`.
  - Any value other than 345600, 5 or the defaults refutes my numbers. A non-zero delay, a filter policy, or PITR / deletion protection on means a module version that sets them is needed for an exact copy.
- `git apply --check patch.diff`, then `bin/planectl env diff staging prod`. Expect no code difference for all four services.
- `bin/planectl verify --static`. Expect 0 FAIL, plus `WARN H1-registry` for the v1 calls in staging and prod notify and search.
- `bin/planectl plan prod/notify` and `bin/planectl plan prod/search`. Expect "No changes": this confirms prod is unchanged. Run the same for every dev stack.
- `python3 deploy/deploy.py --all`, then `bin/planectl verify --all`. Expect exit 0.
- `aws ssm get-parameter --name /tp/staging/platform/release`. Expect `2026.11.4`.
- `aws kms describe-key --key-id alias/tp-staging-data`. Expect a separate key with rotation on.
- `aws s3api get-bucket-encryption` on both staging buckets. Expect the staging key ARN.
- `aws s3api get-bucket-encryption --bucket tp-search-snapshots-000000000000`. Expect it is still prod's key.
- `aws iam get-role-policy --role-name tp-staging-payments-worker --policy-name main`. Expect only `tp-staging-*` ARNs and the staging key.
- `bin/planectl inventory --env staging` and `bin/planectl keys report`. Expect no object shared with another state object, and no NOTE about another environment's key.

## 5. Files read

- **Request and tooling**: `README.md`, `bin/planectl`, `planectl/{__init__,cli,stacks,backend,tofu,policy,nodestroy,migrate,registry}.py`, the heads of `planectl/commands/{drift,live}.py`, `gate/engine.py`, `gate/rules/*.py`, `tests/gate/test_gate_repository.py`.
- **Deploy**: `deploy/deploy.py`, `deploy/support.py`, `deploy/components/{bootstrap,stacks,release,search_snapshots}.py`, `.github/workflows/deploy.yml` (head), `CODEOWNERS`, `.gitignore`.
- **Catalog, migrations, registry**: `catalog/{environments,services}.yaml`, `migrations/0001_*.hcl`, `migrations/0002_*.hcl`, `modules/registry.lock`.
- **Modules**: `context/v1.0`, `kms/v1.0`, `queue/v1.2`, `queue/v2.1`, `topic/v1.2`, `topic/v2.0`, `bucket/v1.5`, `bucket/v2.1`, `role/v2.0`, `param/v2.0`, `table/v2.0` (all `*.tf`).
- **Stacks**: dev and prod `{platform,payments,notify,search}/{main.tf,terraform.tf,stack.yaml}`, and prod payments' `.terraform.lock.hcl` (other lock files compared with `cmp`).
- **Policies**: `policies/*.rego`, `policies/lib/*.rego`.
- **Docs**: `docs/architecture.md`, ADRs 0001-0008 and 0010-0020, `docs/conventions/naming.md`, `docs/runbooks/{catalog-changes,apply,releases,new-service,planectl-commands}.md`, `docs/services/{README,platform,payments,notify,search}.md`.
- **Which files told me what**:

  | Cause | Files |
  |---|---|
  | 1 | `catalog/*.yaml`, `modules/context/v1.0/outputs.tf`, `gate/rules/h2_catalog.py` |
  | 2 | `stacks/prod/notify/main.tf`, `modules/topic/v1.2/main.tf`, `modules/queue/v1.2/main.tf`, ADR 0004 |
  | 3 | `stacks/prod/search/main.tf`, `modules/bucket/v1.5/main.tf`, `deploy/components/search_snapshots.py`, `migrations/0002_split_search_state.hcl`, ADR 0004 |
  | 4 | `deploy/components/release.py`, ADR 0015 |
  | 5 | `docs/runbooks/apply.md` ("Live tuning"), `modules/queue/v1.2/main.tf`, `modules/table/v2.0/main.tf` |
  | 6 | ADR 0007, ADR 0013, `modules/registry.lock`, `gate/rules/h1_registry.py` |
