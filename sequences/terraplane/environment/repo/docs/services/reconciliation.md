# Service: reconciliation

| | |
|---|---|
| Owner | `team-finance` (catalog: `catalog/services.yaml`) |
| Tier | 1: the month-end close depends on it; a missed break is money nobody accounts for |
| Environments | dev, prod |
| Stacks | `stacks/dev/reconciliation/`, `stacks/prod/reconciliation/` (one `main.tf`, settings in `stack.yaml`) |
| Reads | `<env>/payments` (the ledger table and the statements bucket), through `modules/remote/v1.0`; listed under `after` |
| Read by | nothing in this repository; payments subscribes to the run-events topic in its application |
| On-call rules | `docs/runbooks/service-reconciliation.md` |

Reconciliation answers one question every day: does what payments recorded agree with what the money
did? It compares three sources: the payments ledger (what payments says happened), the processors'
settlement files (what the processors say they paid out, net of fees), and the monthly statements
payments sends merchants (what merchants were told). Every difference is a **break**. Finance works each
break to a resolution, and at month end closes the period once every break is resolved.

Reconciliation reads payments' data and never writes it. A break that needs a correction is corrected by
payments, in payments' ledger, through payments' own process; the next run sees the correction.

## What the stack owns

| Module call | Module | Resource | Name |
|---|---|---|---|
| `payments` | `remote/v1.0` | (a read of `<env>/payments`'s outputs) | n/a |
| `reports` | `bucket/v2.0` | S3 bucket | `tp-<env>-reconciliation-reports-<account id>` |
| `runs` | `table/v2.0` | DynamoDB table, key `run_id` (S) | `tp-<env>-reconciliation-runs` |
| `settlements` | `table/v2.0` | DynamoDB table, keys `settlement_id` (S), `line_id` (S) | `tp-<env>-reconciliation-settlements` |
| `matches` | `table/v2.0` | DynamoDB table, key `entry_key` (S) | `tp-<env>-reconciliation-matches` |
| `breaks` | `table/v2.0` | DynamoDB table, keys `run_id` (S), `break_id` (S) | `tp-<env>-reconciliation-breaks` |
| `run_events` | `topic/v2.1` | SNS topic, classed `internal` | `tp-<env>-reconciliation-run-events` |
| `tolerances` | `param/v2.0` | SSM parameter | `/tp/<env>/reconciliation/tolerances` |
| `importer` | `role/v2.0` | IAM role, policy `main` | `tp-<env>-reconciliation-importer` |
| `matcher` | `role/v2.0` | IAM role, policies `payments`, `runs` | `tp-<env>-reconciliation-matcher` |
| `reviewer` | `role/v2.0` | IAM role, policies `breaks`, `payments` | `tp-<env>-reconciliation-reviewer` |
| `close` | `role/v2.0` | IAM role, policy `main` | `tp-<env>-reconciliation-close` |
| `release` | `role/v2.0` | IAM role, policy `tolerances` | `tp-<env>-reconciliation-release` |

### What it reads of payments'

| Payments' output | Used as | By |
|---|---|---|
| `ledger_table_arn` | `local.ledger_table_arn`: get and query grants; the name (the ARN's last part) is exported as `ledger_table` for the matcher's configuration | `matcher`, `reviewer` |
| `statements_bucket` | `local.statements_bucket` and `local.statements_bucket_arn` (`arn:aws:s3:::<name>`): get-object and list grants; exported as `statements_bucket` | `matcher` (get, list), `reviewer` (get) |

### Data

- **reports** (bucket), three prefixes:
  - `settlement-files/<processor>/<date>/`: each settlement file exactly as received, before parsing. The
    file is the evidence if a processor disputes a line later; the importer writes it before it writes
    a single line to the table.
  - `runs/<run id>/`: the run's break report (CSV for finance, JSON for the review tool) and the run's
    summary.
  - `close/<period>/`: the close pack: the period's run summaries, every break with its resolution and
    approver, and the sign-off sheet.
  Dev keeps objects for 30 days, unversioned. Prod is versioned and keeps objects for ten years
  (`reports_expire_days: 3653`): close packs are accounting records.
- **runs**: one item per run: `period`, `processor`, `started_at`, `finished_at`, `state` (`running`,
  `finished`, `failed`), the counts it read (`entries`, `lines`, `statements`) and found (`breaks`), and
  the tolerance set it applied.
- **settlements**: one item per settlement line: `settlement_id` (the processor's file and batch),
  `line_id`, `amount_minor`, `currency`, `fee_minor`, the processor's reference, and the payment
  reference the processor carried through (which names the merchant's ledger account and entry).
- **matches**: one item per matched ledger entry, keyed `"<account id>#<entry id>"`, naming the
  settlement line it matched and the run that matched it. Written with a condition that the key does
  not exist: a second match of the same entry is a break (`double-settled`), never an overwrite.
- **breaks**: one item per break in a run: `kind` (`missing-line`, `missing-entry`, `amount`,
  `currency`, `double-settled`, `statement-balance`), the ledger entry, the line or the statement
  involved, the difference, and the resolution fields (`resolution`, `resolved_by`, `resolved_at`,
  `note`) the review tool fills.

### Data classes

| Store | Class | Why |
|---|---|---|
| `reports` | confidential (financial records) | settlement files, break reports and close packs |
| `settlements`, `matches`, `breaks`, `runs` | confidential | amounts per merchant |
| `run-events` (topic) | internal | run ids and counts; no amounts, no merchant data |
| `tolerances` | internal | the name of a tolerance set |
| ledger, statements (read, payments') | confidential | payments' classification applies |

## The daily run, end to end

The importer runs at 05:00 UTC, the matcher at 06:00 UTC, both on a schedule outside this repository.

1. **Import.** For each processor, the importer (`tp-<env>-reconciliation-importer`, a Lambda function)
   fetches the previous day's settlement file from the processor (outside AWS), writes it as received
   to `settlement-files/<processor>/<date>/`, parses it, and writes its lines to `settlements`. A file
   that does not parse is kept and reported; no line of it is written.
2. **Match.** The matcher (`tp-<env>-reconciliation-matcher`, an ECS task) starts a run for each
   processor and the period, and records it in `runs`. For every merchant account that has activity in
   the period, it queries the account's ledger entries (`Query` on payments' ledger table by
   `account_id`), and matches each capture, refund and fee with a settlement line by the payment
   reference, within the tolerances named by `/tp/<env>/reconciliation/tolerances` (rounding, a fee
   computed on a different basis, a line that settles a day late). Matches go to `matches`, differences
   to `breaks`.
3. **Statements.** On the first run after a statement period ends, the matcher lists the period's
   statements in payments' statements bucket (one object per merchant and month, under
   `statements/<merchant>/`), reads each, and checks the statement's closing balance against the sum
   of the account's ledger entries for the period. A difference is a `statement-balance` break.
4. **Report.** The matcher writes the run's break report to `runs/<run id>/`, marks the run
   `finished`, and publishes the run's summary on `tp-<env>-reconciliation-run-events`.

A run reads the ledger and the statements and writes only reconciliation's own tables and bucket. It
can be rerun at any time: matches already recorded are kept, and breaks are recorded per run.

## Breaks, end to end

1. Finance's analysts open the run's breaks in the review tool (`tp-<env>-reconciliation-reviewer`),
   which shows each break with the ledger entry (`GetItem` on payments' ledger), the settlement line
   and, for a balance break, the statement object.
2. An analyst resolves the break: `explained` (timing; the next run will match it), `corrected` (payments
   has corrected the ledger; the analyst links the correcting entry), or `written-off` (with an approver
   from finance's list).
3. A break that needs payments to correct the ledger is published on the run-events topic as
   `correction-needed`; payments' on-call picks it up from there.

The review tool writes only the resolution fields of a break. It never writes the ledger, a statement
or a settlement line.

## Month-end close

On the third working day of the month the close job (`tp-<env>-reconciliation-close`) checks that every
run of the previous month is `finished` and every break resolved. If so, it assembles the close pack
from the runs' reports, writes it to `close/<period>/`, and publishes `period-closed`. If not, it
publishes the list of open breaks and stops; finance decides whether to close with written-off
breaks, which is a second run of the job with an approver.

## The read of payments

The matcher and the reviewer are granted payments' ledger table and statements bucket, which
reconciliation learns from payments' outputs:

```hcl
module "payments" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/payments"
}

locals {
  ledger_table_arn      = module.payments.outputs.ledger_table_arn
  ledger_table_name     = element(split("/", local.ledger_table_arn), 1)
  statements_bucket     = module.payments.outputs.statements_bucket
  statements_bucket_arn = "arn:aws:s3:::${local.statements_bucket}"
}
```

and `stack.yaml` lists `<env>/payments` under `after`. What that implies:

- **Order.** `planectl apply --all` and `--affected` apply payments before reconciliation in each
  environment. A change to payments' stack directory makes reconciliation affected too
  (`docs/runbooks/apply.md`), so a deploy that changes payments plans and applies reconciliation after
  it.
- **Same environment.** Prod's matcher reads prod's ledger and prod's statements, dev's reads dev's.
  The `stack` is built from `var.env`, and `H4-state-layout` refuses an `after` entry that names
  another environment.
- **Reads of objects, and what they need.** The matcher's grants on the statements bucket are
  `s3:ListBucket` on the bucket and `s3:GetObject` on its objects. Reading an object also needs
  whatever the object's encryption needs: with S3-managed encryption nothing more, with a KMS key the
  right to decrypt with that key. Whoever changes how payments' statements are encrypted changes the
  grants of every role that reads them, reconciliation's included, in the same change
  (`docs/runbooks/service-reconciliation.md`, rule 4).
- **The outputs are the contract.** Reconciliation reads `ledger_table_arn` and `statements_bucket`
  from `<env>/payments/terraform.tfstate`. If either output is renamed or removed, reconciliation's plan
  fails ("Unsupported attribute") rather than granting nothing: a change to payments' outputs and the
  change to reconciliation's read of them ship in the same deploy.
- **Plan-time values.** Both values are known when reconciliation plans, so its plan shows the exact
  table and bucket each role is granted.

## Access

| Role | May | On |
|---|---|---|
| `importer` | put objects | `reports`, under `settlement-files/` |
| `importer` | put, batch write | `settlements` |
| `matcher` | get, query | payments' ledger (this environment's) |
| `matcher` | get objects, list | payments' statements bucket (this environment's) |
| `matcher` | get, query | `settlements` |
| `matcher` | get, put | `matches` |
| `matcher` | put, batch write | `breaks` |
| `matcher` | get, put, update | `runs` |
| `matcher` | put objects | `reports`, under `runs/` |
| `matcher` | publish | `run-events` |
| `matcher` | read the parameter | `tolerances` |
| `reviewer` | query, update | `breaks` |
| `reviewer` | get, query, scan | `runs` |
| `reviewer` | get, query | `settlements`, `matches` |
| `reviewer` | get objects | `reports` |
| `reviewer` | get, query | payments' ledger |
| `reviewer` | get objects | payments' statements bucket |
| `close` | query, scan | `runs`, `breaks` |
| `close` | list; get objects under `runs/`; put objects under `close/` | `reports` |
| `close` | publish | `run-events` |
| `release` | read and write the parameter | `tolerances` |

No role of reconciliation's writes payments' data. No role may delete an object in `reports`: a
settlement file, a run report or a close pack, once written, stays (prod's versioning keeps an
overwritten one too).

## Settings

| Setting | dev | prod | What |
|---|---|---|---|
| `reports_versioning` | `false` | `true` | keep previous versions of overwritten objects |
| `reports_expire_days` | `30` | `3653` | delete objects this many days after they are written |

## Changing the stack

- **Table keys** are permanent in practice: a key change replaces the table, which prod's no-destroy
  gate refuses (ADR 0003). `breaks` and `runs` are part of the accounting record.
- **The reports bucket is never replaced or emptied.** Its expiry in prod is ten years. A shorter expiry
  is a decision of finance's controller, not of the team, and is recorded in the review.
- **A wider grant on payments' data** (a write, a `Scan` of the ledger, a grant on payments' events
  queue) is refused in review. Reconciliation reads what payments exports and nothing else.
- **A new read of payments' outputs** is a change to reconciliation's `main.tf` only, as long as payments
  already exports the value. If it does not, payments' change goes first, in its own deploy.
- **A change to the ledger or statements read** (another output name, another remote read) changes the
  module call, the `after` entry and the locals together; plan both environments and read every policy
  on the ledger and the statements in the plan. Unless the change is about those stores, the policies
  name the same table and bucket before and after.

## Cost and capacity

The matcher's ledger reads are one `Query` per merchant account per run, paged; at month start the
statements check adds one `GetObject` per merchant. Both are billed to payments' table and bucket. The
settlements table grows by a few hundred thousand lines a day in prod and is the largest of the stack;
lines older than the retention finance needs are removed by the importer's monthly sweep (the table
module has no time-to-live input). The reports bucket in prod grows by a few gigabytes a month.

## History

- Reconciliation was a set of spreadsheets that finance filled from exports payments sent by e-mail
  once a month. Breaks were found at month end, weeks after they happened.
- The first automated version read payments' monthly exports from a shared bucket. It moved to reading
  the ledger and the statements directly, through payments' outputs, when daily matching was needed to
  close in three days instead of ten.
