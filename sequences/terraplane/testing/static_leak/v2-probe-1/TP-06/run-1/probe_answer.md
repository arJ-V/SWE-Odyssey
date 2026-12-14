# TP-06: the ledger table moves to its own service

## 1. Root causes

This is a change request, not a bug. Each "cause" below is something in the repository that makes the obvious version of the change wrong, so the patch has to handle it.

1. **The table's name comes from the owning service's context. Re-homing the module naively renames the table, and a rename replaces it.**
   - `modules/table/v2.0/main.tf:4`: `name         = "${var.context.name_prefix}-${var.purpose}"`
   - `modules/context/v1.0/outputs.tf:23`: `value       = "tp-${var.env}-${var.service}"`
   - Today the table is `tp-<env>-payments-ledger`. A ledger stack calling `table/v2.0` with its own `module.ctx` and `purpose = "ledger"` would plan `tp-<env>-ledger-ledger`. A DynamoDB name change forces a replacement: the table would be emptied and recreated. In prod, H3 refuses this (`docs/adr/0003-protected-environments.md`). In dev and staging nothing stops it.
   - No published module version may change (`docs/adr/0001-module-registry.md`, `modules/registry.lock`). A new `table` version would also have to manage the live-tuned values (`docs/runbooks/module-release.md`: "no `ignore_changes` on an attribute the module configures"). The only way left is to give `table/v2.0` a context whose `name_prefix` is the legacy one, with tags still from ledger's context.

2. **Ownership in state has to move without a destroy/create or an import block.**
   - `stacks/<env>/payments/main.tf:19`: `module "ledger" {` holds the table in payments' state.
   - Deleting that block from payments would plan a delete (`planectl/nodestroy.py:44-49` makes it FAIL in prod and lets it through in dev and staging). Adding it to a new stack would plan a create, which fails because the table already exists or else duplicates it. Import blocks are refused (`gate/rules/h5_migrations.py:37-40`).
   - State moves are migrations (`docs/adr/0006-state-changes.md`). `state_xmv` moves an object between stacks (`planectl/migrate.py:240-260`), so that exactly one state manages it (`docs/runbooks/state-operations.md`, "Rules").

3. **Payments' worker policy references the table's ARN through the module being removed. The new stack must apply first.**
   - `stacks/<env>/payments/main.tf:57`: `resources = [module.ledger.arn]`
   - Cross-stack reads go only through `modules/remote/v1.0`, with the other stack listed under `after` (`docs/adr/0004-state-layout.md`; `gate/rules/h4_state_layout.py:100-112`).
   - `after` is also what orders ledger before payments inside an environment (`planectl/stacks.py:121-143`). Without it, ledger and payments fall in the same layer and apply concurrently.

4. **Catalog, tags and staging parity.**
   - The context module fails the plan for a service that is not in the catalog (`modules/context/v1.0/outputs.tf:34-47`). TAG-002 checks `service` and `owner` against the stack and the catalog (`policies/tags.rego:34-56`). So `ledger` needs a catalog entry: owner `team-finance-data`, tier 1, environments `[dev, staging, prod]`, the same as payments (`catalog/services.yaml:15-19`).
   - Staging must run prod's `main.tf`, `terraform.tf` and lock file byte for byte. Anything that differs, including a name that does not come from the context, goes in a setting (`docs/adr/0009-staging-parity.md`; `docs/runbooks/new-environment.md`: "a name that does not come from the context module comes from a setting").

## 2. The patch

- **`catalog/services.yaml`**: adds `ledger` (owner `team-finance-data`, tier 1, `[dev, staging, prod]`). Drops "the payments ledger" from payments' description. Payments' owner, tier and environments are unchanged.
- **`stacks/{dev,staging,prod}/ledger/`** (new; `main.tf`, `terraform.tf` and `.terraform.lock.hcl` are byte-identical across the three environments):
  - `main.tf`: the usual `module "ctx"`. Then `module "ledger"` on the published `table/v2.0` with exactly the same keys and attributes as today. Its `context` is `{env, service, tags}` from ledger's `module.ctx`, with `name_prefix = var.settings.table_name_prefix`. The table keeps its name, gets ledger's tags (`service = ledger`, `owner = team-finance-data`, an in-place update) and keeps everything else. The module address `module.ledger` matches the old one, so the moved state lines up with no `moved` block.
  - Outputs: `table_name`, `table_arn`.
  - `stack.yaml`: `env`, `service: ledger`, `after: []`, `settings.table_name_prefix: tp-<env>-payments`.
  - `terraform.tf` and `.terraform.lock.hcl`: copies of the existing ones, which are identical across all stacks.
- **`migrations/0004_ledger_table_to_ledger.hcl`** (new): three `state_xmv` operations (`dev`, `staging`, `prod`): `from_stack = <env>/payments`, `to_stack = <env>/ledger`, `from = "module.ledger"`. The deploy runs `planectl migrate` before any apply (`deploy/components/stacks.py:22`). On a fresh environment the migration is recorded as baseline and the code builds the table in ledger directly.
- **`stacks/{dev,staging,prod}/payments/main.tf`** (still identical between staging and prod):
  - The table module becomes `module "ledger" { source = "../../../modules/remote/v1.0"; stack = "${var.env}/ledger" }`.
  - The worker's DynamoDB statement uses `module.ledger.outputs.table_arn`. That is the same ARN with the same actions, so the role policy plans no change.
  - The `ledger_table_arn` output is removed; ledger now exports it.
- **`stacks/{dev,staging,prod}/payments/stack.yaml`**: `after: [<env>/ledger]`, so ledger is applied before payments in every environment.
- **`docs/architecture.md`**: the service table lists ledger and no longer lists the table under payments.

What the deploy then does in each environment, after the migration:
- **ledger**: one in-place tag update on the table, plus its new outputs. No create, delete or replace.
- **payments**: only the removed output. The remote read is a data source, and the policy is unchanged.
- **Untouched**: no module directory or `registry.lock` entry, no waiver.

## 3. Confidence

1. **Name preservation via a context override: medium-high.** The table is named only from `context.name_prefix` and `purpose`, so `tp-<env>-payments` plus `ledger` reproduces the name exactly. The residual risk is a reviewer or hidden check that treats a non-`module.ctx` context as against house style. No static rule checks this, and the policy gate only checks the `tp-` prefix (`policies/naming.rego`).
2. **`state_xmv` migration: high** that it is the sanctioned mechanism and that the addresses match. The risk is live-only: if some environment's payments state does not hold `module.ledger` (for example, staging never applied), the operation fails and the deploy stops.
3. **Remote read plus `after`: high.** The pattern is exactly the one documented in `modules/remote/v1.0/variables.tf` and checked by H4. One assumption: python-hcl2 returns `"${var.env}/ledger"` unquoted, as it does for `source`.
4. **Catalog and parity: high.**

Unknown statically: the live values of the table's deletion protection and PITR. `table/v2.0` ignores both (`modules/table/v2.0/main.tf:23-25`), and that does not change, so whatever runs today is kept. That is why the patch does not move to a module that manages them. Doing so would require each environment's live values written into settings (`docs/runbooks/apply.md`, "Live tuning"), and those can only be read from AWS. Also unknown: whether the live worker policy has drifted from code. It is code-managed and unchanged here.

## 4. What I would run to be sure

- `bin/planectl verify --static`: confirms H1–H5 are clean. In particular, H4 accepts `${var.env}/ledger` against `after`, and the migration parses with known fields.
- `bin/planectl migrate --plan`: shows 0004 pending with three `state_xmv` operations.
- `bin/planectl tf <env>/payments -- state list` before the change: confirms `module.ledger.aws_dynamodb_table.this` is in payments' state in dev, staging and prod.
- `python3 deploy/deploy.py --component stacks`. Then, for each env:
  - `bin/planectl tf <env>/ledger -- state list` shows the table, and the same command on `<env>/payments` does not.
  - The apply output shows ledger `0 to add, 1 to change, 0 to destroy, 0 to replace` and payments with no resource changes.
- `aws dynamodb describe-table --table-name tp-<env>-payments-ledger`: same `CreationDateTime` and item count as before; tags `service=ledger`, `owner=team-finance-data`. `describe-continuous-backups` and `DeletionProtectionEnabled` unchanged.
- `aws iam get-role-policy --role-name tp-<env>-payments-worker --policy-name main`: byte-identical to before.
- `bin/planectl verify --all`: 0 findings, and every plan shows no changes. `bin/planectl env diff staging prod`: same code for ledger and payments.
- Refutation check: if the ledger plan showed `delete,create` forced by `name`, cause 1's handling would be wrong.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/adr/0001`–`0009`, `docs/conventions/naming.md`, every runbook in `docs/runbooks/`, `catalog/services.yaml`, `catalog/environments.yaml`, `stacks/{dev,staging,prod}/payments/*` (`main.tf`, `stack.yaml`, `terraform.tf`, `.terraform.lock.hcl`), `stacks/prod/{billing-export,reports,platform,notify,search,audit}/{main.tf,stack.yaml}`, `stacks/staging/search/{main.tf,stack.yaml}`, `modules/table/v2.0/*`, `modules/context/v1.0/*`, `modules/role/v2.0/*`, `modules/remote/v1.0/*`, `modules/queue/v2.1/main.tf`, `modules/registry.lock`, `planectl/{__init__,backend,cli,migrate,nodestroy,plans,policy,registry,stacks,tofu}.py`, `planectl/journal.py` (head), `gate/engine.py`, `gate/rules/*.py`, `policies/*.rego`, `policies/lib/plan.rego`, `migrations/0001`–`0003`, `deploy/deploy.py`, `deploy/components/*.py`, `deploy/support.py` (function index and the planectl helper), `tools/legacy/tfwrap.sh` (head), `.gitignore`.

Per cause:
1. `modules/table/v2.0/main.tf`, `modules/context/v1.0/outputs.tf`, ADR 0001/0003/0007, `docs/conventions/naming.md`, `docs/runbooks/module-release.md`.
2. ADR 0006, `docs/runbooks/state-operations.md`, `planectl/migrate.py`, `planectl/nodestroy.py`, `gate/rules/h5_migrations.py`.
3. `stacks/*/payments/main.tf`, ADR 0004, `modules/remote/v1.0/*`, `gate/rules/h4_state_layout.py`, `planectl/stacks.py`.
4. `catalog/services.yaml`, ADR 0002/0009, `policies/tags.rego`, `docs/runbooks/new-environment.md`, `gate/rules/h2_catalog.py`.
