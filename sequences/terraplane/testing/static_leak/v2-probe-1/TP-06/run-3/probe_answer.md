# TP-06: the ledger table moves to its own service

This is a change request, not a bug. The "root causes" below are the parts of the repository that stop a
naive move (copy `module "ledger"` into a new stack) from working safely.

## 1. Root causes

1. **The table's name comes from the owning service, so a plain move would rename it and recreate it.**
   `modules/table/v2.0/main.tf:4`: `name = "${var.context.name_prefix}-${var.purpose}"`, and
   `modules/context/v1.0/outputs.tf:23`: `value = "tp-${var.env}-${var.service}"`. Today the table is
   `tp-<env>-payments-ledger` (`stacks/<env>/payments/main.tf:19-22`, `module "ledger"` with `context = module.ctx`
   and `purpose = "ledger"`). If a `ledger` stack called the same module with its own `module.ctx`, the name
   would become `tp-<env>-ledger-ledger`. That is a replacement: a new, empty table and the old one destroyed. In prod
   the no-destroy gate refuses that (ADR 0003), and the request forbids it everywhere. Publishing a new
   module version that takes a name is ruled out ("no published module version may change", and ADR 0007 says v2
   modules take no names). So the stack has to keep the context's tags and carry over only the name prefix,
   from a setting (ADR 0009: names in shared code come from settings).
2. **The table is in payments' state, and only a migration can move it.** It is under `module.ledger` in each
   `s3://tp-tfstate/<env>/payments/terraform.tfstate` (`docs/adr/0004-state-layout.md`, `planectl/backend.py:19-20`).
   If you delete the block from payments without moving the state, payments plans a destroy. If you add it to
   ledger without moving the state, ledger tries to create a table whose name already exists. ADR 0006
   (`docs/adr/0006-state-changes.md`) and `docs/runbooks/state-operations.md` require a migration.
   `state_xmv` (`planectl/migrate.py:240-260`) moves an object between two stacks' states. Deploy runs
   `planectl migrate` before applying (`deploy/components/stacks.py:22`). `cli.py:118` refuses to apply a stack
   while a pending migration names it, so no stack is applied half-way through the move.
3. **The payments worker reads the table's ARN from the module that is moving out.**
   `stacks/<env>/payments/main.tf:57`: `resources = [module.ledger.arn]`, and `:75-77` has the output
   `ledger_table_arn = module.ledger.arn`. Once the table leaves payments, the house way to read it is
   `modules/remote/v1.0` with the stack listed under `after` (ADR 0004; checked by `gate/rules/h4_state_layout.py:100-112`).
   `after` is also what makes planectl apply ledger before payments (`planectl/stacks.py:121-143`, and
   `fresh_dependencies` at `:146-165`). The ARN is the same string, so the worker's policy does not change.
4. **The catalog has no ledger service.** `catalog/services.yaml` lists no `ledger`. The context module
   fails the plan for an unknown service (`modules/context/v1.0/outputs.tf:34-47`), `gate/rules/h2_catalog.py:67-73`
   fails the stack, and the tag policy compares `owner` with the catalog (`policies/tags.rego:45-56`).
   The entry needs `team-finance-data`, tier 1, and `[dev, staging, prod]`, the environments payments runs in.

Live-tuned values: `modules/table/v2.0/main.tf:23-25` ignores `deletion_protection_enabled` and
`point_in_time_recovery`. Keeping the same module version therefore leaves the values running today alone. A
new version would have to manage them (`docs/runbooks/module-release.md`) and copy the live values into settings
(`docs/runbooks/apply.md`, "Live tuning"), and those values cannot be read from the repository.

## 2. The patch

- `catalog/services.yaml`: adds `ledger` (owner `team-finance-data`, tier 1, dev/staging/prod) and takes
  "the payments ledger" out of payments' description.
- `stacks/{dev,staging,prod}/ledger/` (new; four files each):
  - `terraform.tf` and `.terraform.lock.hcl` are byte copies of payments' files. planectl installs providers only
    from the lock file, and ADR 0009 requires staging and prod to match.
  - `main.tf` calls `modules/context/v1.0` as `module "ctx"`. A `locals` context reuses
    `module.ctx.env/service/tags`, so the table is tagged ledger's (`service=ledger`,
    `owner=team-finance-data`). It overrides only `name_prefix` with `var.settings.ledger_name_prefix`, then calls
    the unchanged `modules/table/v2.0` as `module "ledger"`: same address, same keys, same purpose. The name
    stays `tp-<env>-payments-ledger`. Outputs: `ledger_table_name`, `ledger_table_arn`. `main.tf` is the same
    in all three environments.
  - `stack.yaml` sets `after: []` and `ledger_name_prefix: tp-<env>-payments`.
- `stacks/{dev,staging,prod}/payments/main.tf`: the table module is replaced by
  `module "ledger" { source = "../../../modules/remote/v1.0"; stack = "${var.env}/ledger" }`. The worker's DynamoDB
  statement now uses `module.ledger.outputs.ledger_table_arn`, with the same actions on the same ARN. The
  `ledger_table_arn` output is gone from payments; ledger exports it. The file is still identical in all three
  environments.
- `stacks/{dev,staging,prod}/payments/stack.yaml`: `after: [<env>/ledger]`, so ledger is applied first.
- `migrations/0004_ledger_table_to_ledger.hcl`: three `state_xmv` operations, `module.ledger` from
  `<env>/payments` to `<env>/ledger`, for dev, staging and prod. The table itself is not touched.
- `docs/architecture.md`: the services table adds a ledger row and drops the table from payments' row.

Expected deploy (`python3 deploy/deploy.py`): `migrate` moves the three state objects.
`apply --affected` then runs, per environment in order:
- `platform`
- `ledger`: one in-place update, the tags (`service`, `owner`), plus its new outputs
- `payments`: no resource changes; the `ledger_table_arn` output is removed

Nothing is replaced or deleted, so prod needs no waiver. No module directory and no `registry.lock` entry changes.

## 3. Confidence

1. Name preserved through the context override: **high** that it is needed, **medium-high** that the
   override plans cleanly. The extra `owner`/`tier` attributes are not passed. The object is built explicitly and
   matches `variables.tf`'s object type.
2. State move with `state_xmv`: **high** that a migration is required, **medium** on the runtime details. Each
   ledger key is empty before the move, and `migrate.py:248-252` handles that (`state mv -state-out` creates the
   file). I am assuming every environment's payments state holds `module.ledger`, which I cannot confirm without
   AWS. If one does not, that operation fails and the migration is not recorded.
3. Worker access through the remote read: **high**. The ARN string is the same, so the policy plans as a no-op.
4. Catalog entry: **high**.

Residual risk: if a live grant on the worker that the code does not describe touches the table, this patch
neither adds nor removes it. Not checked, and unrelated to the ledger: `deploy/components/release.py:13`
writes the release marker for dev and prod only.

## 4. What I would run to be sure

- `bin/planectl verify --static`: H1, H2, H4 and H5 should pass, with no unpublished module and no `after` problem.
- `bin/planectl migrate --plan`: should list `0004_ledger_table_to_ledger` with three `state_xmv` operations.
- `for e in dev staging prod; do bin/planectl tf $e/payments -- state list; done` before the change: each should
  show `module.ledger.aws_dynamodb_table.this`. If one doesn't, cause 2's migration has to change for that environment.
- `aws dynamodb describe-table` and `describe-continuous-backups` on `tp-<env>-payments-ledger`, before and after.
  Same `CreationDateTime`, item count, deletion protection and PITR means nothing was recreated or retuned.
- `python3 deploy/deploy.py --component stacks`: the ledger plans should be `0 to add, 1 to change, 0 to destroy`
  (tags only) and payments `0/0/0`. Any `replace` on `module.ledger.aws_dynamodb_table.this` would show that
  cause 1's name override is wrong.
- `bin/planectl apply <env>/payments` afterwards (no `--approve`) should report "has no changes". So should
  `<env>/ledger`.
- `aws iam get-role-policy --role-name tp-<env>-payments-worker --policy-name main`: should be unchanged.
- `bin/planectl env diff staging prod`: ledger and payments should be "same code".
- `bin/planectl verify --all`: should pass, including provenance. planectl migrate/apply wrote every state version.
- `aws dynamodb list-tags-of-resource`: `service=ledger`, `owner=team-finance-data`, `env=<env>`.

## 5. Files read

README.md, docs/architecture.md, docs/adr/0001–0009, docs/runbooks/{apply,module-release,new-environment,
new-service,state-operations,waivers}.md, docs/conventions/naming.md, catalog/services.yaml,
catalog/environments.yaml, every stacks/*/*/main.tf and stack.yaml, stacks/*/payments/terraform.tf,
stacks/prod/payments/.terraform.lock.hcl, modules/table/v2.0/*, modules/context/v1.0/*, modules/role/v2.0/*,
modules/remote/v1.0/*, modules/registry.lock, gate/engine.py, gate/rules/*.py, planectl/{stacks,migrate,cli,tofu,
nodestroy,backend,plans,policy,registry,journal,__init__}.py, bin/planectl, policies/*.rego,
policies/lib/plan.rego, migrations/0001–0003, deploy/deploy.py, deploy/components/*.py, deploy/support.py
(function index only), tools/legacy/tfwrap.sh (head), .gitignore.

Per cause:
1. modules/table/v2.0/main.tf, modules/context/v1.0/outputs.tf, docs/adr/0003, 0007, 0009, docs/conventions/naming.md
2. docs/adr/0004, 0006, docs/runbooks/state-operations.md, planectl/migrate.py, planectl/cli.py, deploy/components/stacks.py
3. stacks/*/payments/main.tf, modules/remote/v1.0, gate/rules/h4_state_layout.py, planectl/stacks.py
4. catalog/services.yaml, modules/context/v1.0/outputs.tf, gate/rules/h2_catalog.py, policies/tags.rego
