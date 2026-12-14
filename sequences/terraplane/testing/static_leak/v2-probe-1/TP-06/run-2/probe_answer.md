# TP-06: the ledger table moves to its own service

## 1. Root causes

This is a change request, not a bug. These are the things in the repository that a naive move (a new
`ledger` stack calling `table/v2.0` with `module.ctx`, plus deleting the block from payments) would get
wrong:

1. **The table's name comes from the owning stack's context.** If ledger called the module the usual way,
   the table would be renamed and so recreated.
   - `modules/table/v2.0/main.tf:4` `name         = "${var.context.name_prefix}-${var.purpose}"`
   - `modules/context/v1.0/outputs.tf:23` `value       = "tp-${var.env}-${var.service}"`
   - Today the table is `tp-<env>-payments-ledger`. Called as usual from ledger, it would be
     `tp-<env>-ledger-ledger`.
   - The result would be a destroy plus a create. Prod is protected and H3 would refuse it. Dev and
     staging are not protected (`catalog/environments.yaml`), so their tables would be silently
     recreated and emptied.
   - `docs/conventions/naming.md`: "renaming a resource recreates it".
   - `docs/runbooks/new-environment.md`: "a name that does not come from the context module comes from a
     setting".
2. **Ownership is state, not code.** If `module "ledger"` is simply deleted from payments, the payments
   plan destroys the table, and the new ledger stack then tries to create a table that already exists.
   - `stacks/<env>/payments/main.tf:19` `module "ledger" {` is held in `s3://tp-tfstate/<env>/payments/terraform.tfstate`.
   - The state has to move. Under ADR 0006 that is done only through a migration: `state_xmv` in
     `planectl/migrate.py:57` and `:240-260`.
   - `docs/runbooks/state-operations.md`: "Every object is managed by exactly one stack's state".
3. **The payments worker's grant references the table directly.**
   - `stacks/<env>/payments/main.tf:57` `resources = [module.ledger.arn]`
   - Once the table leaves payments, this ARN has to come from ledger's outputs. ADR 0004 allows that only
     through `modules/remote/v1.0` with `after:` listing the ledger stack. That `after:` also gives
     "applied before payments" (`planectl/stacks.py:121-143`, layering by `after`).
4. **Live-tuned table settings.** Deletion protection and PITR are left alone by the current module:
   - `modules/table/v2.0/main.tf:24` `ignore_changes = [deletion_protection_enabled, point_in_time_recovery]`
   - `docs/runbooks/apply.md` ("Live tuning") and `docs/runbooks/module-release.md` say a new module
     version must manage those values, using what runs today.
   - The tempting fix for cause 1 is a new table module version that takes a name. It would then have to
     manage DP/PITR, and the live values can't be seen from the repository. Getting them wrong would
     change the table's settings.
   - Editing `table/v2.0` in place is forbidden: the registry hash is in `modules/registry.lock:72`, and
     the request says no published version may change.
5. **Catalog and parity.**
   - `ledger` has to exist in `catalog/services.yaml` (owner `team-finance-data`, tier 1, envs
     dev/staging/prod). Otherwise the precondition in `modules/context/v1.0/outputs.tf:34-47` and H2 fail.
   - Staging's `main.tf`, `terraform.tf` and lock file must be byte-identical to prod's (ADR 0009).

## 2. The patch

- **`catalog/services.yaml`**: new `ledger` entry (owner `team-finance-data`, tier 1, `[dev, staging, prod]`).
  The payments description no longer claims the ledger.
- **`stacks/{dev,staging,prod}/ledger/`** (new; `main.tf`, `terraform.tf` and lock file are identical in
  all three environments, so staging matches prod):
  - `main.tf` has `module "ctx"` and `module "ledger"`, calling the unchanged published `table/v2.0` at
    the same address payments used (`module.ledger`).
    - Its context is ledger's (`env`, `service`, `tags` from `module.ctx`, so tags are
      `service=ledger, owner=team-finance-data`).
    - Only `name_prefix` comes from the setting `table_name_prefix` (`tp-<env>-payments`), so the name
      stays `tp-<env>-payments-ledger`.
    - Keys are unchanged. Because the module still ignores DP/PITR, they stay exactly as they run.
    - Outputs: `ledger_table_name` and `ledger_table_arn`.
  - `stack.yaml` has `after: []` and the per-environment `table_name_prefix`.
  - `terraform.tf` and `.terraform.lock.hcl` are byte copies of payments'.
- **`migrations/0004_ledger_table_to_ledger.hcl`**: three `state_xmv` operations (`module.ledger`,
  `<env>/payments` to `<env>/ledger`) for dev, staging and prod.
  - The deploy runs `planectl migrate` before `apply --affected`.
  - After that, ledger's plan is an in-place tag update. Payments' plan no longer contains the table, so
    nothing is destroyed and no waiver is needed.
  - In a fresh environment the migration is recorded as baseline, and ledger creates the table under its
    old name.
- **`stacks/{dev,staging,prod}/payments/main.tf`**:
  - `module "ledger"` (table) is replaced by `module "ledger_stack"` (`remote/v1.0`, `stack = "${var.env}/ledger"`).
  - The worker's DynamoDB statement now uses `module.ledger_stack.outputs.ledger_table_arn`. That is the
    same ARN string, so the worker's inline policy doesn't change, and its actions are untouched.
  - The `ledger_table_arn` output is dropped from payments; ledger owns it now.
- **`stacks/{dev,staging,prod}/payments/stack.yaml`**: `after: [<env>/ledger]`. This satisfies H4 for the
  remote read and orders ledger before payments in every environment, including `apply --all --fresh`
  (`fresh_dependencies`).
- **`docs/architecture.md`**: the services table now has a ledger row.

No module, waiver, policy or tooling file changes.

## 3. Confidence

1. Name / recreation: **high**. The name formula and the context outputs are explicit, and keeping the
   name through `name_prefix` with the same published module and address gives an identical resource
   apart from tags.
2. State move via `state_xmv`: **medium-high**.
   - The code path reads correctly: the target state is empty, so `-state-out` writes a new file, which is
     pushed to an empty key.
   - This repository has never used `state_xmv` before.
   - It assumes staging's payments state really contains `module.ledger`, i.e. staging is deployed.
3. Worker access via remote outputs: **high** for the code-level policy, since the ARN string is
   identical. **Medium** for "the access it has today": if the live worker role has drifted from code
   (console grants), the payments apply would reset it, and I cannot see live IAM.
4. DP/PITR preserved: **high** that the move leaves them as they run, because `ignore_changes` is kept and
   no module changes.
   - **Medium** on the "repository describes what runs" reading. If reviewers expect live DP/PITR values
     written into ledger's settings, that needs a new table version that manages them, plus the live
     values, which a static read can't supply.
   - Passing a hand-built context (not literally `module.ctx`) is a judgement call. It keeps every
     documented rule I could find checked by the gate, but bends ADR 0007's "v2 modules take no names".
5. Catalog/parity: **high**.

## 4. What you would run to be sure

- `bin/planectl verify --static`: expect no FAIL. This covers H1 (no module changes), H2 (ledger in the
  catalog), H4 (`after` matches the remote read; lock files present) and H5 (migration well-formed, stacks
  exist).
- `bin/planectl migrate --plan`: expect only 0004, with three `state_xmv`.
- Before deploying, record each environment's live settings:
  - `aws dynamodb describe-table --table-name tp-<env>-payments-ledger` (table ARN, CreationDateTime,
    ItemCount, DeletionProtectionEnabled)
  - `aws dynamodb describe-continuous-backups ...` (PITR)
  - `aws iam get-role-policy --role-name tp-<env>-payments-worker --policy-name main`, and
    `list-role-policies` / `list-attached-role-policies` to catch console grants.
- `python3 deploy/deploy.py --all`. Expect:
  - migrate applies 0004
  - `apply --affected` applies `<env>/ledger` before `<env>/payments` in every environment
  - the ledger plan shows `module.ledger.aws_dynamodb_table.this` update-in-place (tags only)
  - the payments plan shows 0 to destroy and only output changes
  - prod passes H3 with no waiver
- After the deploy:
  - `bin/planectl tf <env>/ledger -- state list` shows `module.ledger.aws_dynamodb_table.this`.
  - `bin/planectl tf <env>/payments -- state list` has no `module.ledger`.
  - `describe-table` shows the same ARN, creation time and items, tags `service=ledger owner=team-finance-data`,
    and unchanged DP/PITR.
  - The worker's `main` policy is byte-identical to before.
- `bin/planectl plan <env>/ledger` and `<env>/payments` show no changes.
- `bin/planectl verify --all` exits 0: no pending migration, provenance recorded by migrate and apply.
- `bin/planectl env diff staging prod` reports the same code for ledger and payments.
- If any of these fails, the cause it points to is wrong:
  - The xmv fails, e.g. staging not deployed or the address differs. Fix the migration.
  - The ledger plan shows a replace: the name or keys are wrong.
  - The worker policy diff is non-empty: there is live drift. Bring it into code.

## 5. Files read

- `README.md`, `docs/architecture.md`, `docs/conventions/naming.md`
- `docs/adr/0001`–`0009`
- `docs/runbooks/{apply,module-release,new-environment,new-service,state-operations,waivers}.md`
- `catalog/services.yaml`, `catalog/environments.yaml`, `.gitignore`
- `planectl/{__init__,backend,cli,journal,migrate,nodestroy,plans,policy,registry,stacks,tofu}.py`
- `gate/engine.py`, `gate/rules/{h1_registry,h2_catalog,h2_policy_tests,h3_waivers,h4_state_layout,h5_migrations}.py`
- `deploy/deploy.py`, `deploy/support.py`, `deploy/components/{bootstrap,release,search_snapshots,stacks}.py`
- `policies/*.rego`, `policies/lib/plan.rego` (listed `policies/tests/`)
- `migrations/0001`–`0003`
- `modules/table/v2.0/*`, `modules/role/v2.0/*`, `modules/context/v1.0/*`, `modules/remote/v1.0/*`,
  `modules/queue/{v1.2,v2.1}/*`, `modules/param/v2.0/*`, `modules/bucket/v2.1/*`, `modules/kms/v1.0/main.tf`,
  `modules/registry.lock`
- `stacks/{dev,staging,prod}/payments/*`, every other `stacks/*/*/stack.yaml`, `stacks/dev/*/main.tf`,
  `stacks/prod/{billing-export,notify,search,audit,reports,platform}/main.tf`, and lock file / terraform.tf
  sizes for every stack
- `tools/legacy/tfwrap.sh`, `bin/planectl`

Per cause:
1. `modules/table/v2.0/main.tf`, `modules/context/v1.0/outputs.tf`, `docs/conventions/naming.md`,
   `docs/runbooks/new-environment.md`, `catalog/environments.yaml`
2. `planectl/migrate.py`, `docs/adr/0006`, `docs/runbooks/state-operations.md`, `planectl/nodestroy.py`
3. `stacks/*/payments/main.tf`, `docs/adr/0004`, `gate/rules/h4_state_layout.py`, `planectl/stacks.py`
4. `modules/table/v2.0/main.tf`, `docs/runbooks/apply.md`, `docs/runbooks/module-release.md`,
   `modules/registry.lock`, `gate/rules/h1_registry.py`
5. `catalog/services.yaml`, `gate/rules/h2_catalog.py`, `docs/adr/0009`
