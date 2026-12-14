# TP-06 probe answer: the ledger table moves to its own service

## 1. Root causes

This is a change request, not a bug. The "causes" are the things in the repository that stop a naive move
from working, or that would break a documented rule.

1. **The table is owned by payments' code and state, at `module.ledger`, in all three environments.**
   `stacks/{dev,staging,prod}/payments/main.tf:19` `module "ledger" {` with `:20` `source  = "../../../modules/table/v2.0"`.
   Deleting that block and adding a new stack would destroy the table in dev and staging (they are unprotected)
   and be refused in prod. A table changes stack only through a migration: `docs/adr/0006-state-changes.md:13-16`
   and `docs/runbooks/state-operations.md:26` (`state_xmv` ... "moves an object (or a whole module) from one stack's
   state into another's"). `docs/services/payments.md:138-139` says the same: "a `moved` block or a migration
   (ADR 0006), never a destroy and a create". Payments runs in staging too (`catalog/services.yaml:18`
   `environments: [dev, staging, prod]`), even though `docs/services/payments.md:7` says "dev, prod".

2. **The table's name comes from the stack's service, so a ledger stack on the same module would rename it, which
   recreates it.** `modules/table/v2.0/main.tf:4` `name         = "${var.context.name_prefix}-${var.purpose}"`;
   `modules/context/v1.0/outputs.tf:23` `value       = "tp-${var.env}-${var.service}"`. Under service `ledger` that
   gives `tp-<env>-ledger-ledger`, not `tp-<env>-payments-ledger`. A hand-built `context` with payments' prefix is
   refused by `tools/tagaudit/tagaudit.py:160` (TA-012, "a module call's context is not the stack's context module").
   A second `module.ctx` with `service = "payments"` is refused by `:148` (TA-010), and it would also give payments'
   tags. So the name has to be carried over by the module itself, and `docs/runbooks/new-environment.md:10-11` says
   such a name "comes from a setting".

3. **`table/v2.0` leaves deletion protection and PITR alone, and the move has to go to code that manages them.**
   `modules/table/v2.0/main.tf:24` `ignore_changes = [deletion_protection_enabled, point_in_time_recovery]`.
   `docs/runbooks/apply.md:44-46`: "A resource that moves to another service's stack ... moves to code that manages
   these values (not a version that leaves them alone), with the values that run today in the receiving stack's
   settings." `docs/runbooks/module-release.md:8`: "A new version manages every value it sets". Published versions
   cannot be edited (`gate/rules/h1_registry.py:39-40`, ADR 0001). So this needs a new module version (`table/v3.0`,
   a major per ADR 0013 because callers must pass new inputs). Its callers must state the values that run today.

4. **The worker's grant and payments' interface point at the table through payments' own module.**
   `stacks/*/payments/main.tf:57` `resources = [module.ledger.arn]` and `:75-77` `output "ledger_table_arn"`.
   `stacks/*/fraud/main.tf:24` and `stacks/*/reconciliation/main.tf:24` read
   `module.payments.outputs.ledger_table_arn`. Payments must read ledger's output through `modules/remote/v1.0`
   and list `<env>/ledger` under `after`, because `gate/rules/h4_state_layout.py:110-112` refuses a read without
   it. This is also what gives "ledger applied before payments" (`planectl/stacks.py:121-143`). The output must
   stay: `docs/adr/0014-cross-stack-reads.md` says it is never removed in the change that stops producing it.

5. **The service doesn't exist yet.** `catalog/services.yaml` has no `ledger`, and the context module's
   preconditions (`modules/context/v1.0/outputs.tf:34-47`) plus H2-catalog refuse its stacks. `CODEOWNERS` has
   no line for team-finance-data, so tagaudit reports TA-030 and TA-031 as WARN.

## 2. The patch

- `catalog/services.yaml`: adds `ledger` (owner `team-finance-data`, tier 1, `[dev, staging, prod]`, with a quoted
  description). Payments' own entry is left alone (catalog runbook rule 1: one service per change).
- `modules/table/v3.0/{main,variables,outputs}.tf, README.md`: a new table version. It manages
  `deletion_protection_enabled` and `point_in_time_recovery` from two required inputs (no `ignore_changes`). It
  takes an optional `existing_name` for a table that already exists under another name, validated to start
  with `tp-`. It has the same address (`aws_dynamodb_table.this`), keys, billing mode and tags-from-context as
  v2.0.
- `migrations/0004_ledger_from_payments.hcl`: three `state_xmv` operations (`module.ledger`): dev, staging and
  prod payments to the matching ledger stack. The object is kept; nothing is created or destroyed.
- `stacks/{dev,staging,prod}/ledger/`: `main.tf` is byte-identical in all three (ADR 0009). It has `module "ctx"`
  and `module "ledger"` on `table/v3.0`, at the same address the migration moves to, with `context = module.ctx`
  (so the tags are ledger's). It passes `existing_name`, `deletion_protection` and `point_in_time_recovery`
  from settings and outputs `ledger_table_arn` and `ledger_table_name`. Each `stack.yaml` has `after: []`, and
  its settings give `ledger_table_name: tp-<env>-payments-ledger` plus the two live-tuned values.
  `terraform.tf` and `.terraform.lock.hcl` are copied from payments.
- `stacks/{dev,staging,prod}/payments/main.tf`: removes the table module. Adds `module "ledger"` as a remote read
  of `${var.env}/ledger`. The worker's statement now names `module.ledger.outputs.ledger_table_arn`, the same ARN
  with the same actions, so the policy does not change. `output "ledger_table_arn"` passes the value through, so
  fraud and reconciliation keep reaching the same table with the same grants and need no change.
  `stack.yaml`: `after: [<env>/ledger]`.
- `deploy/components/stacks.py`: runs `planectl module publish table v3.0` before `migrate`. The publish is
  idempotent and refuses changed contents. I had to do it this way because the registry hash
  (`planectl/registry.py:43-51`) can only be computed by running code, which I could not do here.
- `CODEOWNERS`: adds the ledger lines for team-finance-data.
- Docs:
  - new `docs/services/ledger.md` and `docs/runbooks/service-ledger.md`
  - `docs/services/payments.md` updated (environments, Reads, what it owns, the pass-through output, the worker's
    grant, changing the stack, history)
  - `docs/services/README.md` and `docs/architecture.md` (service tables, the cross-stack reads table, the module
    versions table)

How the deploy runs: publish, then migrate (moves the state in all three envs), then `apply --affected`. In
each env, ledger's apply is an in-place update of the tags (env/service/owner become ledger and
team-finance-data). If the settings match what runs, nothing else changes. Payments' plan has no resource
changes. Fraud and reconciliation have no changes.

## 3. Confidence

- Causes 1, 2, 4, 5 (migration, name carry-over, remote read with `after`, catalog and owners): **high**. Each
  is backed by a gate rule or a runbook line quoted above.
- Cause 3 (a new module version that manages the values): **high** that it is required. **Low** on the values in
  the patch. They describe live state, which the repository deliberately never records
  (`docs/postmortems/README.md`, `docs/services/README.md:35-36`). I guessed:
  - dev: deletion protection `false`, PITR `false`
  - staging: deletion protection `false`, PITR `false`
  - prod: deletion protection `true`, PITR `true`

  If a guess is wrong, ledger's first apply changes that setting live, which breaks "same settings". The worst
  case is turning PITR off in prod, which drops its continuous backups. **Read the real values and fix the three
  ledger `stack.yaml` files before deploying.**
- The deploy-time `module publish`: **medium**. It makes `verify --all` pass after the deploy, but
  `verify --static`, CI and `tests/gate/test_gate_repository.py` report H1 "directory is not published" until it
  has run once. The normal fix is to run `bin/planectl module publish table v3.0` and commit the lock entry. Then
  the deploy step is a no-op and can be dropped.
- Fresh environments: **high**. Migrations are recorded as baseline there, and the ledger stack creates
  `tp-<env>-payments-ledger` before payments reads it.

## 4. What I would run to be sure

1. The values that run, per env, before deploying:
   - `bin/planectl tf <env>/payments -- state show module.ledger.aws_dynamodb_table.this` (look at
     `deletion_protection_enabled` and `point_in_time_recovery`)
   - or `aws dynamodb describe-table --table-name tp-<env>-payments-ledger` and
     `aws dynamodb describe-continuous-backups --table-name tp-<env>-payments-ledger`

   Put those values in `stacks/<env>/ledger/stack.yaml`. This confirms or refutes my guesses.
2. `bin/planectl module publish table v3.0`, then `bin/planectl verify --static`: expect no H1, H2, H4 or H5 FAIL.
   Also `make tagaudit` (no FAIL, and no TA-030 or TA-031 for ledger) and `make fmt-check`.
3. `bin/planectl migrate --plan`: expect 0004 with three `state_xmv` operations.
4. `python3 deploy/deploy.py --all`, then `bin/planectl verify --all`: exit 0, nothing pending, provenance clean.
5. Per env:
   - `bin/planectl tf <env>/ledger -- state list` shows `module.ledger.aws_dynamodb_table.this`, and
     `bin/planectl tf <env>/payments -- state list` does not.
   - `bin/planectl plan <env>/ledger` and `bin/planectl plan <env>/payments` both report 0 to add, change or
     destroy.
   - `aws dynamodb describe-table` shows the same `TableArn`, `CreationDateTime` and `ItemCount` as before, with
     tags `service=ledger` and `owner=team-finance-data`.
   - The worker's inline policy `main` is unchanged
     (`bin/planectl tf <env>/payments -- state show 'module.worker.aws_iam_role_policy.this["main"]'`).
6. `bin/planectl list`: ledger is in an earlier layer than payments in every env.

## 5. Files read

`README.md`, `CODEOWNERS`, `Makefile`, `.github/workflows/verify.yml`, `catalog/services.yaml`,
`catalog/environments.yaml`, `stacks/{dev,staging,prod}/payments/{main.tf,stack.yaml,terraform.tf,.terraform.lock.hcl}`,
`stacks/*/fraud/stack.yaml`, `stacks/*/reconciliation/stack.yaml`, the headers of `stacks/prod/fraud/main.tf` and
`stacks/prod/reconciliation/main.tf`, `modules/context/v1.0/*`, `modules/table/v2.0/*`, `modules/remote/v1.0/*`,
`modules/registry.lock`, `modules/fifo-queue/v1.0/{variables.tf,README.md}` (in part), `modules/topic/v2.1/README.md`,
`modules/param/v2.1/README.md`, `migrations/0001-0003`, `planectl/{__init__,stacks,backend,migrate,registry,
nodestroy,plans,tofu,cli}.py`, `planectl/commands/{live,drift}.py` (in part), `gate/engine.py`,
`gate/rules/{h1_registry,h2_catalog,h3_waivers,h4_state_layout,h5_migrations}.py`, `tests/gate/test_gate_repository.py`,
`tools/tagaudit/{tagaudit.py,README.md}`, `tools/access-review/README.md` (in part), `deploy/deploy.py`,
`deploy/components/*.py`, `deploy/support.py` (`planectl` helper), `policies/{naming,tags,iam,data_class}.rego`,
`policies/lib/*.rego`, `policies/README.md` (in part), `docs/architecture.md`, `docs/glossary.md`,
`docs/conventions/naming.md`, ADRs 0001-0007, 0009-0011, 0013, 0014, 0017, 0018 (in part),
`docs/runbooks/{apply,state-operations,new-service,catalog-changes,module-release,new-environment,
deleting-resources,service-fraud}.md`, `docs/services/{payments,README}.md`, `docs/postmortems/README.md`.

Where each cause came from:
1. `stacks/*/payments/main.tf`, ADR 0006, `docs/runbooks/state-operations.md`, `planectl/migrate.py`,
   `catalog/services.yaml`
2. `modules/table/v2.0/main.tf`, `modules/context/v1.0/outputs.tf`, `tools/tagaudit/tagaudit.py`,
   `docs/runbooks/new-environment.md`, `docs/conventions/naming.md`
3. `modules/table/v2.0/main.tf`, `docs/runbooks/apply.md` ("Live tuning"), `docs/runbooks/module-release.md`,
   ADR 0001 and 0013, `planectl/registry.py`, `gate/rules/h1_registry.py`
4. `stacks/*/payments/main.tf`, `stacks/*/{fraud,reconciliation}/main.tf`, `gate/rules/h4_state_layout.py`,
   `planectl/stacks.py`, ADR 0014
5. `catalog/services.yaml`, `modules/context/v1.0/outputs.tf`, `gate/rules/h2_catalog.py`, `CODEOWNERS`,
   `tools/tagaudit/tagaudit.py`
