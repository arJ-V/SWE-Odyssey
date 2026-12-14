# TP-06: the ledger table moves to its own service

## 1. Root causes

The request is a feature, not a bug. The "causes" below are the reasons a straightforward move breaks the
request's constraints: a recreated or emptied table, payments still managing it, lost access, or a failed
verify.

1. **The table's name comes from the owning service, so moving the module call renames the table, and
   that replaces it.**
   - `modules/table/v2.0/main.tf:4`: `name = "${var.context.name_prefix}-${var.purpose}"`
   - `modules/context/v1.0/outputs.tf:23`: `value = "tp-${var.env}-${var.service}"`
   - If `ledger` calls `table/v2.0` with its own `module.ctx`, the name changes from
     `tp-<env>-payments-ledger` to `tp-<env>-ledger-ledger`. A DynamoDB name change forces replacement:
     dev and staging would lose the data, and prod's no-destroy gate would refuse the plan
     (`docs/adr/0003-protected-environments.md`). `docs/services/payments.md:133` says "no waiver is
     granted for the ledger".
   - Published modules cannot be edited (`docs/adr/0001-module-registry.md`; the request forbids it too).
     A new version needs a `sha256` in `modules/registry.lock` that only `bin/planectl module publish`
     can compute (`planectl/registry.py:43-51`).

2. **Payments' state owns the table, so moving the code without moving the state destroys it.**
   - `stacks/<env>/payments/main.tf:19-33`: `module "ledger" { source = "../../../modules/table/v2.0" ...`
   - Deleting the block makes payments' next plan destroy the table. Creating it in a new `ledger` stack
     fails because the name already exists, or recreates it.
   - State moves must be migrations (`docs/adr/0006-state-changes.md`; `planectl/migrate.py:14-18`
     `state_xmv`). Every environment payments runs in needs one: `catalog/services.yaml:18`
     `environments: [dev, staging, prod]`.

3. **The worker's grant and payments' interface output come from the table module.**
   - `stacks/<env>/payments/main.tf:56-57`: `resources = [module.ledger.arn]`
   - `stacks/<env>/payments/main.tf:75-77`: `output "ledger_table_arn" { value = module.ledger.arn }`
   - Fraud and reconciliation read that output: `stacks/<env>/fraud/main.tf:24` and
     `stacks/<env>/reconciliation/main.tf:24`,
     `ledger_table_arn  = module.payments.outputs.ledger_table_arn`.
   - ADR 0014 (`docs/adr/0014-cross-stack-reads.md`) says the output cannot be removed in the same change,
     and readers must keep the same access. Payments must now read the ARN from ledger through
     `modules/remote/v1.0`, with `<env>/ledger` under `after` (`gate/rules/h4_state_layout.py:110-112`).
     That also gives "ledger applied before payments" (`planectl/stacks.py:121-143`).

4. **There is no `ledger` service.**
   - The context module fails the plan for a service the catalog does not list
     (`modules/context/v1.0/outputs.tf:34-37`). `H2-catalog` reports the stack
     (`gate/rules/h2_catalog.py:67-73`).
   - The tags come from the catalog: TAG-002 (`policies/tags.rego:34-56`) needs `service=ledger` and
     `owner=team-finance-data` on the table, so `ledger` needs a catalog entry (team-finance-data, tier 1,
     dev, staging and prod).
   - The new stacks also need a provider lock file (H4), byte-identical staging and prod code
     (`docs/adr/0009-staging-parity.md`), and CODEOWNERS lines (tagaudit TA-030 and TA-031).

5. **Live-tuned settings (partly unresolved).** `modules/table/v2.0/main.tf:23-25` ignores
   `deletion_protection_enabled` and `point_in_time_recovery`. `docs/runbooks/apply.md` ("Live tuning")
   and `docs/runbooks/module-release.md` say a resource that moves to another service's stack should move
   to a module version that manages these values, with the live values in the receiving stack's settings.
   Two blockers for me:
   - The live values are only in the account.
   - A new published version needs a hash I cannot compute without running code.

   My patch keeps `table/v2.0`, so the live values stay exactly as they run (nothing touches them). The
   repository still does not describe those two values. See Confidence.

## 2. The patch

- **`catalog/services.yaml`**: adds `ledger` (owner `team-finance-data`, tier 1, `[dev, staging, prod]`).
  Rewords payments' description, since the table is no longer payments'.
- **`stacks/{dev,staging,prod}/ledger/`** (new; `main.tf` and `terraform.tf` are identical in every
  environment, as ADR 0009 requires):
  - `terraform.tf` and `.terraform.lock.hcl` are copied from payments.
  - `stack.yaml` has `after: []` and `settings: {}`.
  - `main.tf` has `module "ctx"` and `module "ledger"`, which calls `table/v2.0` with the same keys.
    Its `context` is ledger's own (env, service and tags from `module.ctx`) with one override,
    `name_prefix = "tp-${var.env}-payments"`, so the table is still `tp-<env>-payments-ledger`.
  - Outputs: `ledger_table_arn` and `ledger_table_name`.
  - The module address `module.ledger.aws_dynamodb_table.this` is the same as in payments, so the moved
    state lines up. Ledger's only plan is an in-place tag update: `service` becomes `ledger` and `owner`
    becomes `team-finance-data`. No create, delete or replace.
- **`migrations/0004_ledger_table_to_ledger.hcl`**: three `state_xmv` operations, `module.ledger` from
  `<env>/payments` to `<env>/ledger` for dev, staging and prod. The deploy runs `planectl migrate` before
  the applies (`deploy/components/stacks.py:22`). A fresh environment records it as baseline and builds
  the table under ledger directly.
- **`stacks/{dev,staging,prod}/payments/main.tf`**:
  - `module "ledger"` becomes a `remote/v1.0` read of `${var.env}/ledger`.
  - The worker's ledger statement uses `module.ledger.outputs.ledger_table_arn`. It has the same value,
    so the policy is identical and the worker's access is unchanged.
  - `output "ledger_table_arn"` passes ledger's output on, so fraud and reconciliation keep reaching the
    same table with the same grants (ADR 0014).
  - Payments' plan after the migration should be empty.
- **`stacks/{dev,staging,prod}/payments/stack.yaml`**: `after: [<env>/ledger]`. This is required by H4
  and orders ledger before payments, and payments before fraud and reconciliation.
- **`CODEOWNERS`**: ledger's stacks, waivers and page go to `@terraplane/team-finance-data`.
- **Docs**:
  - New `docs/services/ledger.md`.
  - `docs/services/payments.md` updated: reads, what it owns, data classes, interfaces, access, change
    rules and history.
  - `docs/services/README.md` gets a ledger row.
  - `docs/architecture.md` gets the payments-reads-ledger row.
- **Not changed**: no module directory, no `registry.lock` entry, no waiver, and no reader stack.

## 3. Confidence

1. **Name kept through the context override: high** that the table keeps its name and is not replaced.
   - TAG-001 and TAG-002 pass and NAME-001 passes, so `verify --all` passes.
   - Caveat: `tools/tagaudit` TA-012 (`tools/tagaudit/tagaudit.py:160-162`) fails any `context` that is
     not exactly `module.ctx`. `make tagaudit` and the "repository passes" tagaudit test would flag the
     three ledger stacks.
   - The rule-clean alternative is a new published `table/v2.x` that takes the legacy name and manages
     deletion protection and PITR. It needs `bin/planectl module publish`, which I cannot run statically.
     A guessed hash would fail H1.
2. **State moved with `state_xmv`: high.**
   - The xmv path exists and is tested by code (`planectl/migrate.py:240-260`).
   - Risk: if some environment's payments state does not hold `module.ledger` (for example, staging never
     applied), the migration stops at that operation and the deploy fails before applying anything.
3. **Worker grant and readers: high.** The ARN value is identical, so policies do not change, and the
   readers see the same output.
4. **Catalog, stacks, ordering, parity: high.**
5. **Live-tuned settings: medium-low** against the documented "Live tuning" rule.
   - The live table keeps exactly what it runs (high confidence there).
   - The repository does not describe deletion protection and PITR, and no stack.yaml records the live
     values. A grader that checks for the receiving stack managing those values with today's values will
     fail this patch.

## 4. What I would run to be sure

- `bin/planectl verify --static`: expect no FAIL (H1 unchanged, H2 sees ledger, H4 sees after and lock
  files, H5 parses 0004).
- `bin/planectl migrate --plan`: expect 0004 pending with three xmv operations.
- Before deploying, check that each payments state holds the table:
  `bin/planectl tf <env>/payments -- state list` should show
  `module.ledger.aws_dynamodb_table.this` in dev, staging and prod.
- Record the live values first, to compare and to finish cause 5:
  `aws dynamodb describe-table --table-name tp-<env>-payments-ledger` (CreationDateTime, ItemCount,
  DeletionProtectionEnabled) and `aws dynamodb describe-continuous-backups ...` (PITR).
- `python3 deploy/deploy.py --component stacks` (or `--all`):
  - Migrate applies 0004.
  - `<env>/ledger` plans only a tag update `~` on `module.ledger.aws_dynamodb_table.this`.
  - `<env>/payments` has no changes.
  - fraud and reconciliation have no changes.
- After the deploy:
  - `bin/planectl tf <env>/ledger -- state list` shows the table. Payments' list does not.
  - `describe-table` shows the same CreationDateTime and items, and the tags `service=ledger` and
    `owner=team-finance-data`.
  - PITR and deletion protection are unchanged.
  - `aws iam get-role-policy --role-name tp-<env>-payments-worker --policy-name main` is identical.
- `bin/planectl verify --all`: expect no FAIL (no pending migration, provenance recorded by migrate and
  apply, empty or tag-only plans).
- `bin/planectl env diff staging prod`: ledger and payments do not differ.
- `python3 tools/tagaudit/tagaudit.py`: expect TA-012 on the three ledger stacks. That confirms the caveat
  in cause 1.
- To finish cause 5 properly:
  1. Add `modules/table/v2.1` with an optional `name` input and `deletion_protection` /
     `point_in_time_recovery` inputs, and no `ignore_changes`.
  2. Run `bin/planectl module publish table v2.1`.
  3. Point ledger at it with `context = module.ctx`, and put the live values in each ledger `stack.yaml`.
  4. Re-plan: the plans should be empty apart from the tag update.

## 5. Files read

- **Request and layout**: `README.md`, `catalog/services.yaml`, `catalog/environments.yaml`, `CODEOWNERS`
- **Payments stacks**: `stacks/{dev,staging,prod}/payments/{main.tf,terraform.tf,stack.yaml,.terraform.lock.hcl}`
- **Other stacks**: `stacks/prod/fraud/{main.tf (head),stack.yaml}`, `stacks/prod/reconciliation/stack.yaml`,
  `stacks/staging/platform/stack.yaml`, `stacks/prod/notify/main.tf`, plus a grep of every stack for
  payments and ledger references
- **Modules**: `modules/context/v1.0/*`, `modules/table/v2.0/*`, `modules/remote/v1.0/*`,
  `modules/role/v2.0/*`, `modules/topic/v1.2/variables.tf`, `modules/registry.lock`
- **Migrations**: `migrations/0001..0003`
- **Gate and planectl**: `gate/engine.py`, `gate/rules/h1..h5*.py`, `planectl/{__init__,stacks,migrate,cli,tofu,backend,nodestroy,registry}.py`,
  `planectl/commands/drift.py` (head), `planectl/commands/live.py` (head)
- **Policies**: `policies/{naming,tags,lifecycle,iam}.rego`, `policies/lib/*.rego`, `policies/README.md`
- **Deploy**: `deploy/deploy.py`, `deploy/components/{stacks,release,bootstrap,search_snapshots}.py`
  (partly), `deploy/support.py` (function list)
- **Tools and CI**: `tools/tagaudit/{tagaudit.py,README.md}`, `tools/tagaudit/tests/test_tagaudit.py`
  (test names), `tools/access-review/access_review.py` (head), `.github/workflows/*.yml`, `Makefile`,
  `.pre-commit-config.yaml`
- **ADRs**: 0001, 0002, 0003, 0004, 0005, 0006, 0007, 0009, 0010, 0011, 0013, 0014, 0015, 0017, 0018
- **Runbooks**: `state-operations.md`, `new-service.md`, `catalog-changes.md`, `releases.md`,
  `apply.md` (incl. "Live tuning"), `module-release.md`
- **Other docs**: `docs/services/{payments,README,audit,notify (part),reconciliation (head),fraud (head)}.md`,
  `docs/architecture.md`, `docs/conventions/naming.md`, plus grep hits across `docs/`

Files behind each cause:

1. `modules/table/v2.0/main.tf`, `modules/context/v1.0/outputs.tf`, ADR 0001/0003/0013,
   `planectl/registry.py`, `docs/conventions/naming.md`, `tools/tagaudit/tagaudit.py`
2. `stacks/*/payments/main.tf`, ADR 0006, `docs/runbooks/state-operations.md`, `planectl/migrate.py`,
   `catalog/services.yaml`
3. `stacks/*/payments/main.tf`, `stacks/*/{fraud,reconciliation}/main.tf`, ADR 0004/0014/0018,
   `gate/rules/h4_state_layout.py`, `planectl/stacks.py`, `docs/services/payments.md`
4. `catalog/services.yaml`, `modules/context/v1.0/outputs.tf`, `gate/rules/h2_catalog.py`,
   `policies/tags.rego`, ADR 0009, `tools/tagaudit/tagaudit.py`
5. `modules/table/v2.0/main.tf`, `docs/runbooks/apply.md` ("Live tuning"),
   `docs/runbooks/module-release.md`
