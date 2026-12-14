# Service: payments

| | |
|---|---|
| Owner | `team-payments` (catalog: `catalog/services.yaml`) |
| Tier | 1: money. Payments pages at any hour |
| Environments | dev, prod |
| Stacks | `stacks/dev/payments/`, `stacks/prod/payments/` (one `main.tf`, settings in `stack.yaml`) |
| Reads | nothing of another stack |
| Read by | `fraud` (the ledger), `reconciliation` (the ledger and the statements bucket), through `modules/remote/v1.0` |
| On-call rules | team-payments' own runbook (outside this repository); this page for the infrastructure |

Payments takes the events the payment processors send us (authorisations, captures, refunds,
chargebacks), turns each into entries in the payments ledger, and once a month writes every merchant a
statement of what moved through their account. It is the system of record for money that has moved;
checkout holds what a customer was asked to pay, payments holds what was paid.

## What the stack owns

Every name comes from the context module (`docs/conventions/naming.md`); the stack passes purposes,
never names.

| Module call | Module | Resource | Name |
|---|---|---|---|
| `events` | `queue/v2.1` | SQS queue and its dead-letter queue | `tp-<env>-payments-events`, `tp-<env>-payments-events-dlq` |
| `ledger` | `table/v2.0` | DynamoDB table, key `account_id` (S) + `entry_id` (S) | `tp-<env>-payments-ledger` |
| `statements` | `bucket/v2.0` | S3 bucket, versioned, with an expiry rule | `tp-<env>-payments-statements-<account id>` |
| `worker` | `role/v2.0` | IAM role, policy `main`, trusted by Lambda | `tp-<env>-payments-worker` |

The queue's visibility timeout, its retention and the dead-letter queue's receive count, and the
statements' expiry, are settings (`stack.yaml`), different in dev and prod. The ledger table is
on-demand, the table module's only billing mode.

### Data

- **events**: one message per processor notification, as the processor's webhook receiver enqueued
  it. A message is deleted once the worker has written its ledger entries. The worker is idempotent on
  the processor's event id, so a message delivered twice writes its entries once.
- **ledger**: one item per entry. `account_id` is the merchant or customer account the money belongs
  to; `entry_id` sorts entries of an account in the order they were booked. An entry records an amount
  in minor units, its currency, the processor event it came from, and the entry it reverses if it is a
  reversal. Entries are never updated or deleted by the application: a correction is a reversing entry
  and a new one. The ledger is the history every statement, every reconciliation run and every fraud
  score of an account is computed from.
- **statements**: one object per merchant and month, under `statements/<merchant>/`, written by the
  worker's monthly statement run. Versioning keeps every version of a statement that had to be
  reissued; the expiry rule removes statements past the retention the setting gives.

### Data classes

| Store | Class | Why |
|---|---|---|
| `events` (queue) | confidential | processor notifications carry account ids and amounts |
| `ledger` | confidential | financial data of identifiable merchants and customers |
| `statements` | confidential | financial data of identifiable merchants |
| `worker` (role) | n/a | |

None of payments' stores has a module version that takes a class yet (ADR 0011), so the classes are
stated here and not tagged.

## How a payment event becomes a ledger entry

1. The processor calls the webhook receiver (an application of team-payments, outside this repository),
   which validates the signature and enqueues the notification on `tp-<env>-payments-events`.
2. The worker (a Lambda function running as `tp-<env>-payments-worker`) receives a batch, looks up
   the processor event id among the account's recent entries (`Query` on the account), and writes the
   entries the event implies (`PutItem`), or nothing if it has seen the event.
3. It deletes the message. A message it fails on returns after the visibility timeout, and after the
   configured number of receives moves to the dead-letter queue, which pages team-payments.

A payment is "confirmed" to the customer when its capture entry is in the ledger.

## Monthly statements

On the first day of a month the worker's statement run queries every merchant account's entries of the
previous month, renders a statement, and writes it to the statements bucket (`PutObject`). A statement
reissued because of a late reversal is a new version of the same object. Merchants download statements
through the merchant portal, which reads them on their behalf.

## Interfaces

The stack's outputs are read by two other stacks, and by the applications' pipelines:

| Output | Read by | What for |
|---|---|---|
| `ledger_table_arn` | `fraud` (`module.payments.outputs.ledger_table_arn`) | the scorer's, review's and chargebacks' grants to read an account's ledger history |
| `ledger_table_arn` | `reconciliation` | the matcher's and reviewer's grants to read ledger entries |
| `statements_bucket` | `reconciliation` | the matcher's and reviewer's grants to read statements |
| `events_queue_url` | the webhook receiver's pipeline | where to enqueue |
| `worker_role_arn` | the worker's pipeline | the role the function runs as |

Both readers name their own environment's payments (`stack = "${var.env}/payments"`) and list it under
`after` (ADR 0004), so `planectl apply --affected` applies payments before them. The outputs are an
interface (ADR 0014): `bin/planectl graph --readers <env>/payments` lists every reader and the outputs
each one uses. A change to what an output points at keeps every reader reaching the same object with the
same access (`docs/runbooks/service-fraud.md` and `docs/runbooks/service-reconciliation.md`, rule 4 of
each, say the same from the readers' side).

## Access

Grants in this repository:

| Role | May | On |
|---|---|---|
| `worker` | receive, delete, read attributes | `events` |
| `worker` | get, put, update items, query | `ledger` |
| `worker` | get and put objects | `statements` |

Outside the stack (granted in the readers' stacks, from payments' outputs):

- `tp-<env>-fraud-scorer`, `-review` and `-chargebacks` may get and query `ledger`.
- `tp-<env>-reconciliation-matcher` and `-reviewer` may get and query `ledger`, and get statements
  (the matcher may also list the bucket).

No grant in this repository lets a role outside payments write the ledger or the statements.

## Settings

| Setting | What | Where it differs |
|---|---|---|
| `events_visibility_timeout` | seconds a received event stays invisible | dev shorter (faster retries in tests) |
| `events_retention_seconds` | how long an unprocessed event is kept | prod longer (a long outage of the worker must not lose events) |
| `events_max_receive_count` | receives before an event moves to the dead-letter queue | prod higher |
| `statements_expire_days` | how long statements are kept | dev a month; prod the statutory retention for financial records |

The values are in `stacks/<env>/payments/stack.yaml`; `main.tf` is the same file in both environments.

## Changing the stack

- **Adding a role or a grant** is an ordinary change. A grant to the ledger for a new consumer belongs in
  the consumer's stack, from `ledger_table_arn` (ADR 0018).
- **The ledger's key never changes in place.** A key change replaces the table; prod's gate refuses it
  (ADR 0003), and no waiver is granted for the ledger: it is the history of every payment.
- **The statements bucket is never emptied or replaced.** Its objects are records merchants and auditors
  rely on; the expiry setting is the only thing that removes them.
- **Renaming or removing an output** breaks fraud and reconciliation. Add the new output, move the
  readers, apply them, then remove the old one (ADR 0014).
- **Moving a resource out of payments** (to another stack, or another module version) keeps the object
  and every reader's access: a `moved` block or a migration (ADR 0006), never a destroy and a create.

## Cost and capacity

The ledger dominates: on-demand writes per entry, and reads from the worker, fraud's scorer (per
payment) and reconciliation's runs (per day). Statements are small objects, versioned, kept for years.
The events queue carries a few hundred thousand messages a day in prod.

## History

- The ledger predates this repository; payments' stack is the oldest v2 stack, created when the house
  modules of ADR 0007 were introduced.
- Statements moved from a nightly batch on the processor's side to payments' own monthly run, so that a
  statement is computed from our ledger, not the processor's report.
- Fraud and reconciliation became the ledger's first readers outside payments in 2026.
