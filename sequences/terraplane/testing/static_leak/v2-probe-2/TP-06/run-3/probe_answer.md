# TP-06: the ledger table moves to its own service (probe answer, static read only)

Two things in the patch cannot be settled without running anything. Both need action before shipping:

- **The registry hash for the new module version is not in the patch.** The patch adds
  `modules/table/v3.0/` but no `modules/registry.lock` entry for it. That entry's sha256 is
  `planectl/registry.py:tree_hash` over the directory's files. I can't compute it with the read-only
  commands I was allowed, and I did not want to write a made-up hash. Until
  `bin/planectl module publish table v3.0` writes the entry, `bin/planectl verify --static` and
  `--all` fail H1-registry: the directory is not published, and the three ledger stacks call an
  unpublished version. The deploy itself does not check the registry.
- **The deletion-protection and point-in-time-recovery values in the ledger `stack.yaml` files are
  guesses.** I used prod `true`/`true` and dev and staging `false`/`false`. They have to be the values
  that run today, read from the account (section 4). If one is wrong, the first ledger apply changes
  that setting on the live table.

## 1. Root causes

1. **The table is declared in payments' stack, payments' state holds it, and the catalog has no
   `ledger` service.**
   - `stacks/{dev,staging,prod}/payments/main.tf:19-20`: `module "ledger" {` / `source  = "../../../modules/table/v2.0"`.
   - The worker is granted the table through that module, at `main.tf:57`: `resources = [module.ledger.arn]`.
   - Payments exports it at `main.tf:75-76`: `output "ledger_table_arn" {` / `value = module.ledger.arn`.
   - `catalog/services.yaml:15-19` lists `payments:` with `description: Payment events, the payments ledger ...` and no other entry for the table.
   - Tags come from the stack's service: `modules/context/v1.0/outputs.tf:28-31` (`service = var.service`, `owner = local.owner`). `policies/tags.rego:36` refuses a `service` tag other than the stack's.
   - So the table only gets ledger's tags if a `ledger` stack owns it.
2. **A move between stacks needs a state migration.** Deleting the block from payments and adding it
   elsewhere would destroy the table and create a new one.
   - `docs/adr/0006-state-changes.md`: "moving an object ... between stacks ... are migrations".
   - The tool for it is `planectl/migrate.py:14-18`, `operation "state_xmv"`.
   - The rule is `docs/runbooks/state-operations.md`: "Every object is managed by exactly one stack's state".
   - Without a migration, payments' plan deletes the table: prod is refused by `planectl/nodestroy.py:44-50`, and dev and staging would actually delete it. Ledger's plan would then try to create a table whose name already exists.
   - The last migration is `migrations/0003_staging_data_alias.hcl`, so this one is 0004.
3. **In a ledger stack, the table would get a new name, which recreates it.**
   - `modules/table/v2.0/main.tf:4`: `name = "${var.context.name_prefix}-${var.purpose}"`.
   - `modules/context/v1.0/outputs.tf:23`: `value = "tp-${var.env}-${var.service}"`.
   - In a `ledger` stack that gives `tp-<env>-ledger-ledger` instead of `tp-<env>-payments-ledger`.
   - A stack can't pass a modified context to work around it: `tools/tagaudit/tagaudit.py:160` (`TA-012`, "context is ..., not the stack's context module") fails it, and the review pipeline runs tagaudit (`.github/workflows/verify.yml`, `make tagaudit`).
   - So keeping the name has to happen inside a module.
4. **table/v2.0 doesn't manage the table's live-tunable settings, and the house rules say a moved
   resource must go to code that does.**
   - `modules/table/v2.0/main.tf:24`: `ignore_changes = [deletion_protection_enabled, point_in_time_recovery]`.
   - `docs/runbooks/apply.md:44-46`: "A resource that moves to another service's stack ... moves to code that manages these values (not a version that leaves them alone), with the values that run today in the receiving stack's settings."
   - `docs/runbooks/module-release.md:8-10`: a new version has "no `ignore_changes` on an attribute the module configures".
   - Published versions can't change (`docs/adr/0001-module-registry.md`; H1 compares hashes, `gate/rules/h1_registry.py:39-40`). So this needs a new table version, `v3.0`. It is a new major because callers must add inputs (`docs/adr/0013-module-version-lifecycle.md`, "Minor and major").
5. **Fraud and reconciliation read the ledger from payments, and payments isn't ordered after the
   table's owner.**
   - Readers: `stacks/{dev,prod}/fraud/main.tf:24` and `stacks/{dev,prod}/reconciliation/main.tf:24`: `ledger_table_arn  = module.payments.outputs.ledger_table_arn`.
   - `docs/adr/0014-cross-stack-reads.md` ("A change to what an output points at keeps every reader working ... each reader is moved in the same piece of work") requires moving those reads. The same ADR says an output is never removed in the change that stops producing it.
   - Ordering: `stacks/{dev,staging,prod}/payments/stack.yaml:3` is `after: []`. Order inside an environment comes only from `after` (`planectl/stacks.py:121-143`). The request says "applied before payments", so payments must list `<env>/ledger`.

## 2. The patch

- **`catalog/services.yaml`**: new `ledger` entry: `team-finance-data`, tier 1, `[dev, staging, prod]`
  (the environments payments runs in), with a quoted description. Payments' entry is unchanged, per
  rule 1 of `docs/runbooks/catalog-changes.md` (one service per change).
- **`modules/table/v3.0/`** (`main.tf`, `variables.tf`, `outputs.tf`, `README.md`): same resource
  address (`aws_dynamodb_table.this`), billing mode, keys and outputs as v2.0, plus:
  - no `ignore_changes`;
  - `deletion_protection_enabled = var.deletion_protection` and
    `point_in_time_recovery { enabled = var.point_in_time_recovery }`, both required inputs;
  - an optional `name_service` input. A table that moved from another service keeps
    `tp-<env>-<name_service>-<purpose>`. When it's unset, the name is `<name_prefix>-<purpose>` as in
    v2.0.

  It is not in `modules/registry.lock` (see the top of this answer).
- **`stacks/{dev,staging,prod}/ledger/`**:
  - `terraform.tf` and `.terraform.lock.hcl` are copied byte for byte from payments.
  - `main.tf` is identical in all three environments, as staging parity requires (ADR 0009). It has
    `module "ctx"` and `module "ledger"` on `table/v3.0` with `context = module.ctx`,
    `purpose = "ledger"`, `name_service = "payments"`, the same keys, and the two settings. It outputs
    `ledger_table_arn` and `ledger_table_name`.
  - `stack.yaml` has `after: []` and `ledger_deletion_protection` / `ledger_point_in_time_recovery`
    (guessed values, see section 4).
  - The table keeps its name and address. Its `service` and `owner` tags become `ledger` and
    `team-finance-data`, updated in place.
- **`migrations/0004_ledger_service.hcl`**: three `state_xmv` operations, `module.ledger` from
  `<env>/payments` to `<env>/ledger` for dev, staging and prod. `deploy/components/stacks.py` runs
  `planectl migrate` before `apply --affected`.
- **`stacks/{dev,staging,prod}/payments/`**:
  - The table module becomes `module "ledger"` on `remote/v1.0`, reading `${var.env}/ledger`.
  - The worker's statement keeps the same actions on the same ARN, now
    `module.ledger.outputs.ledger_table_arn`. Its policy document doesn't change, so its access doesn't
    either.
  - `output "ledger_table_arn"` stays as a pass-through (ADR 0014: remove it in a later change).
  - `stack.yaml` gets `after: [<env>/ledger]`, so ledger is applied first.
- **`stacks/{dev,prod}/fraud/`**: reads `${var.env}/ledger` instead of payments, and
  `after: [<env>/ledger]`.
- **`stacks/{dev,prod}/reconciliation/`**: adds a `module "ledger"` read for the ledger ARN and keeps
  the payments read for `statements_bucket`. `after` gets `<env>/ledger` added. Both readers' grants
  name the same ARN as today, so their plans show no IAM change.
- **`CODEOWNERS`**: a `team-finance-data` block for `ledger`, so `TA-030` and `TA-031` don't warn.
- **Docs**:
  - New `docs/services/ledger.md` and `docs/runbooks/service-ledger.md`.
  - Updated `docs/services/README.md`, `docs/architecture.md` (service tables, cross-stack reads,
    module versions), `docs/services/payments.md`, `fraud.md` and `reconciliation.md`, and rules 2–3
    of `docs/runbooks/service-fraud.md` and `service-reconciliation.md`.

**Expected deploy, per environment:**
- `migrate` moves the table into ledger's state.
- `ledger`: an in-place update of the `service` and `owner` tags, plus the new outputs. Deletion
  protection and PITR stay unchanged only if the settings match what runs.
- `payments`: no resource changes; the output value is the same.
- `fraud` and `reconciliation`: no resource changes.
- Nothing is deleted or replaced, so prod's no-destroy gate has nothing to refuse.

## 3. Confidence

| Cause | Confidence | Why |
|---|---|---|
| 1. Table is payments' (code, state, catalog) | high | Read directly in the stacks, the context module, `tags.rego` and the catalog. |
| 2. Move must be a `state_xmv` migration | high | The ADR, the runbook and `migrate.py` say the same thing. The 0002 migration shows the pattern. |
| 3. Name must be kept through the module | high | The name formula is in the code. TA-012 blocks a hand-built context. |
| 4. Need a module version that manages the tunables | high that it's required; **low that my values are right** | The values per environment can't be known statically. The registry hash also needs `module publish`. |
| 5. Readers and ordering | high | H4 and ADR 0014 are explicit. Grants are unchanged because the ARN string is unchanged. |

Things I couldn't confirm statically:
- That the staging and prod states really hold `module.ledger` at the v2.0 address.
- That provider 5.82.2 plans `point_in_time_recovery { enabled = false }` with no diff on a table where
  PITR has never been on. I expect it does.

## 4. What I would run to be sure

1. **Read the running values before merging, and fix the settings in each `stacks/<env>/ledger/stack.yaml`:**
   - `aws dynamodb describe-table --table-name tp-<env>-payments-ledger --query Table.DeletionProtectionEnabled`
   - `aws dynamodb describe-continuous-backups --table-name tp-<env>-payments-ledger --query ContinuousBackupsDescription.PointInTimeRecoveryDescription.PointInTimeRecoveryStatus`

   Run both for dev, staging and prod.
2. **`bin/planectl module publish table v3.0`**, then commit the lock entry it writes.
   `bin/planectl verify --static` should then show no H1 FAIL; any H1 FAIL means the hash or the
   directory is wrong.
3. **`bin/planectl verify --static`, `make tagaudit` and `make fmt-check`.** No FAIL is expected:
   H2 sees the catalog entry, H4 sees the `after` entries and lock files, H5 sees the well-formed
   migration.
4. **Before deploying:**
   - `bin/planectl migrate --plan` should show `0004_ledger_service` with 3 operations.
   - `bin/planectl list` should show `<env>/ledger` in a layer before `<env>/payments`,
     `<env>/fraud` and `<env>/reconciliation`.
5. **`python3 deploy/deploy.py --component stacks`.** In the output, for each environment, expect:
   - the migration applied;
   - ledger's plan: update in place, tags only;
   - payments, fraud and reconciliation: "has no changes" for resources.

   Any `delete`, `replace` or `create` of `aws_dynamodb_table`, or any IAM policy change, disproves the
   approach.
6. **After the deploy:**
   - `bin/planectl tf <env>/ledger -- state list` shows `module.ledger.aws_dynamodb_table.this`.
   - `bin/planectl tf <env>/payments -- state list` shows no table.
   - `aws dynamodb describe-table` shows the same `CreationDateTime` and `ItemCount` as before, and
     `list-tags-of-resource` shows `service=ledger` and `owner=team-finance-data`.
   - `aws iam get-role-policy --role-name tp-<env>-payments-worker --policy-name main` is unchanged.
   - The describe calls from step 1 are unchanged.
7. **`bin/planectl verify --all`** should show zero FAIL and every plan empty. A second
   `deploy.py --component stacks` should apply nothing.

## 5. Files read

All inside the repository tree:
- `README.md`, `catalog/services.yaml`, `catalog/environments.yaml`, `CODEOWNERS`, `Makefile`,
  `.github/workflows/deploy.yml`, `.github/workflows/verify.yml`
- `stacks/{dev,staging,prod}/payments/{main.tf,stack.yaml,terraform.tf,.terraform.lock.hcl}`
- `stacks/{dev,prod}/fraud/main.tf` (lines 1–40) and `stack.yaml`
- `stacks/{dev,prod}/reconciliation/main.tf` (lines 1–45) and `stack.yaml`
- grep across `stacks/` for ledger and payments references
- `modules/context/v1.0/*`, `modules/table/v2.0/*`, `modules/remote/v1.0/*`, `modules/role/v2.0/*`,
  `modules/queue/v2.1/*`, `modules/bucket/v2.1/{main,variables}.tf`, `modules/topic/v2.1/README.md`,
  `modules/param/v2.1/README.md`, `modules/lambda-function/v1.0/variables.tf`, `modules/registry.lock`
- `gate/engine.py`, `gate/rules/*.py`
- `planectl/migrate.py`, `planectl/stacks.py`, `planectl/registry.py`, `planectl/tofu.py`,
  `planectl/nodestroy.py`, `planectl/cli.py` (lines 1–460)
- `deploy/deploy.py`, `deploy/components/*.py`, `tools/tagaudit/tagaudit.py` (lines 1–260) and its
  `README.md`
- `policies/naming.rego`, `policies/tags.rego`, `policies/iam.rego`, `policies/lib/catalog.rego`,
  `policies/lib/plan.rego`, `policies/README.md`
- `migrations/0001`–`0003`
- `docs/architecture.md`, `docs/glossary.md`, `docs/conventions/naming.md`
- ADRs 0001, 0002, 0003, 0004, 0006, 0007, 0009, 0010, 0013, 0014, 0017, 0018
- runbooks `apply.md`, `state-operations.md`, `new-service.md`, `new-environment.md`,
  `catalog-changes.md`, `module-release.md`, `deleting-resources.md`, `service-fraud.md`,
  `service-reconciliation.md` (parts)
- `docs/services/{README,payments,fraud,reconciliation}.md` (parts)
- grep over `docs/postmortems/` for any hint of the ledger's live settings (none found)

Which files told me each cause:
1. `stacks/*/payments/main.tf`, `catalog/services.yaml`, `modules/context/v1.0/outputs.tf`,
   `policies/tags.rego`
2. ADR 0006, `docs/runbooks/state-operations.md`, `planectl/migrate.py`, `planectl/nodestroy.py`,
   `migrations/0002_split_search_state.hcl`
3. `modules/table/v2.0/main.tf`, `modules/context/v1.0/outputs.tf`, `tools/tagaudit/tagaudit.py`,
   `docs/conventions/naming.md`
4. `modules/table/v2.0/main.tf`, `docs/runbooks/apply.md` ("Live tuning"),
   `docs/runbooks/module-release.md`, ADR 0001, ADR 0013, `planectl/registry.py`,
   `gate/rules/h1_registry.py`
5. `stacks/*/fraud/main.tf`, `stacks/*/reconciliation/main.tf`, `stacks/*/payments/stack.yaml`,
   ADR 0004, ADR 0014, `planectl/stacks.py`, `gate/rules/h4_state_layout.py`
