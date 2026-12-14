# Service: fraud

| | |
|---|---|
| Owner | `team-risk` (catalog: `catalog/services.yaml`) |
| Tier | 1: every card payment waits for a fraud decision; a wrong decline loses a sale, a wrong allow loses money |
| Environments | dev, prod |
| Stacks | `stacks/dev/fraud/`, `stacks/prod/fraud/` (one `main.tf`, settings in `stack.yaml`) |
| Reads | `<env>/payments` (the ledger table), through `modules/remote/v1.0`; listed under `after` |
| Read by | nothing in this repository; checkout subscribes to the decisions topic in its application, and fraud's own services read their resource names from the config tree at start |
| On-call rules | `docs/runbooks/service-fraud.md` |

Fraud decides, for each card payment, whether it goes ahead, waits for an analyst, or is declined. It
owns the scores it gives, the rules and the block list analysts maintain, the counters that make a burst
of attempts visible, and the review cases. It does not own the payment itself or the ledger: those are
payments'. Fraud reads an account's ledger history as one of its inputs and never writes it.

## What the stack owns

| Module call | Module | Resource | Name |
|---|---|---|---|
| `payments` | `remote/v1.0` | (a read of `<env>/payments`'s outputs) | n/a |
| `scores` | `table/v2.0` | DynamoDB table, key `payment_id` (S) | `tp-<env>-fraud-scores` |
| `rules` | `table/v2.0` | DynamoDB table, key `rule_id` (S) | `tp-<env>-fraud-rules` |
| `blocklist` | `table/v2.0` | DynamoDB table, key `subject` (S) | `tp-<env>-fraud-blocklist` |
| `velocity` | `table/v2.0` | DynamoDB table, keys `subject` (S), `window` (S) | `tp-<env>-fraud-velocity` |
| `cases` | `table/v2.0` | DynamoDB table, key `case_id` (S) | `tp-<env>-fraud-cases` |
| `decisions` | `topic/v2.1` | SNS topic, classed `confidential` (encrypted) | `tp-<env>-fraud-decisions` |
| `model_version` | `param/v2.0` | SSM parameter | `/tp/<env>/fraud/model-version` |
| `thresholds` | `param/v2.0` | SSM parameter | `/tp/<env>/fraud/thresholds` |
| `rules_version` | `param/v2.0` | SSM parameter | `/tp/<env>/fraud/rules-version` |
| `config` | `ssm-tree/v1.0` | SSM parameters, one per resource name, classed `internal` | `/tp/<env>/fraud/config/<key>` |
| `scorer` | `role/v2.0` | IAM role, policies `ledger`, `score` | `tp-<env>-fraud-scorer` |
| `review` | `role/v2.0` | IAM role, policies `cases`, `ledger`, `rules` | `tp-<env>-fraud-review` |
| `chargebacks` | `role/v2.0` | IAM role, policy `main` | `tp-<env>-fraud-chargebacks` |
| `model_release` | `role/v2.0` | IAM role, policy `release` | `tp-<env>-fraud-model-release` |

No bucket and no queue. The model artifacts live in the model registry of the data platform, outside
this repository; the stack holds only the version the scorer loads.

### Data

- **scores**: one item per scored payment: `score` (0 to 1000), `model_version`, `rules_fired` (rule ids),
  `decision` (`allow`, `review`, `decline`), `features` (the inputs the model saw, for the training
  export and for analysts), `scored_at`, and, once the payment's fate is known, `label` (`chargeback`,
  `refund`, `clean`, set by the chargeback handler or the nightly labelling of payments older than 120
  days without a dispute). The scorer writes the item once; only `label` changes afterwards.
- **rules**: one item per rule: `expression` (the rule language of the scorer, over the payment and its
  features), `action` (`review` or `decline`), `enabled`, `priority`, `author`, `approved_by`,
  `changed_at`. A rule that declines needs a second analyst's approval before `enabled` may be set; the
  review tool enforces it.
- **blocklist**: one item per blocked subject. `subject` is `card:<fingerprint>`, `email:<sha-256 of the
  lower-cased address>` or `device:<device id>`; the item carries `reason`, `case_id` (the case that
  blocked it), `added_at` and `expires_at` (blocks expire after a year unless renewed). The scorer treats
  an expired item as absent; the review tool's weekly sweep deletes expired items.
- **velocity**: counters per subject and window. `window` is `1h#<hour>` or `1d#<day>` (UTC), so a
  subject has at most 24 hourly and a few daily items alive. Fields: `attempts`, `declines`,
  `distinct_cards`, `amount_minor`. The scorer increments them with conditional updates. Old windows
  are never read; the table module has no time-to-live input, so the review tool's weekly sweep deletes
  windows older than 30 days.
- **cases**: one item per review case: `payment_id`, `account_id`, `opened_because` (`review` decision or
  `chargeback`), `state` (`open`, `in-review`, `released`, `declined`, `blocked`), `assignee`, `notes`,
  `outcome_at`.

### Data classes

Classes as in `policies/README.md`. Only the topic and the config tree carry a `data-class` tag so far
(the table and parameter module versions fraud uses take no class).

| Store | Class | Why |
|---|---|---|
| `scores` | confidential | payment features include amounts, the merchant and the account |
| `rules`, `thresholds` | confidential | knowing the rules is knowing how to pass them |
| `blocklist` | confidential | personal (pseudonymous): hashed addresses and card fingerprints of people |
| `velocity` | internal | counters, tied to pseudonymous subjects |
| `cases` | confidential | personal: analysts' notes name customers |
| `decisions` (topic) | confidential | a decision names the payment, the account and the rules that fired |
| `model-version`, `rules-version` | internal | version markers |
| `config` (tree) | internal | resource names |
| ledger (read, payments') | confidential | payments' classification applies |

## Scoring a payment, end to end

The scorer runs as an ECS service (`tp-<env>-fraud-scorer`). Checkout's API calls it synchronously
before it asks payments to capture; the call has a 300 ms budget.

1. Checkout sends the payment: account, merchant, amount, currency, card fingerprint, the customer's
   hashed e-mail and device id.
2. The scorer looks up the three subjects in the block list (one `BatchGetItem`). A live block declines
   at once (`decision = decline`, `rules_fired = ["blocklist"]`).
3. It increments and reads the velocity counters of the three subjects for the current hour and day.
4. It queries the account's recent ledger entries (`Query` on payments' ledger table by
   `account_id`, newest first, at most 200 items): captures, refunds and chargebacks of the last 90
   days become features (refund rate, chargeback count, typical amount).
5. It evaluates the enabled rules in priority order, then the model (the version named by
   `/tp/<env>/fraud/model-version`), and compares the score with the thresholds in
   `/tp/<env>/fraud/thresholds`.
6. It writes the `scores` item and publishes the decision on `tp-<env>-fraud-decisions`. A `review`
   decision also opens a case (through the review tool's API, not a direct write).
7. Checkout captures on `allow`, holds the order on `review`, and refuses on `decline`.

When the scorer cannot answer within its budget, checkout treats the payment as `review` and holds it.
That fallback is checkout's; fraud's availability target is set so that it is rare.

### What the ledger read needs

The scorer's step 4 is the only read of payments' data on the hot path, and it is a `Query` by the
table's partition key (`account_id`). That is why the scorer is granted `dynamodb:Query` and
`dynamodb:GetItem` on the ledger table and nothing else of payments': no `Scan` (a scan of the ledger
on the hot path would be a bug, and the grant makes it fail loudly), no write.

## Review, end to end

1. A case is opened by a `review` decision or by a chargeback (below).
2. An analyst takes it in the review tool (`tp-<env>-fraud-review`), which shows the payment's score
   and features, the account's ledger history (the same query the scorer makes, without the 90-day
   limit) and the earlier cases of the same subjects.
3. The analyst releases the payment, declines it, or declines it and blocks one or more subjects. The
   tool writes the outcome to the case, adds block list items, and publishes the outcome on the
   decisions topic.
4. Checkout captures or cancels the held order on the outcome. A held order that no analyst has decided
   after 24 hours is cancelled by checkout; the case stays open for the record.

### Rules and thresholds

Rules are written in the review tool. Saving a rule writes the `rules` item and bumps
`/tp/<env>/fraud/rules-version`; every scorer task notices the new marker within a minute and reloads
the enabled rules. Threshold changes are a JSON document in `/tp/<env>/fraud/thresholds`
(`{"review": 620, "decline": 900}` in shape; the values are risk's), written by the tool only after a
second analyst has approved them. The stack creates both parameters and ignores their values
(`param/v2.0`): an apply never undoes a rule or threshold change, and those changes never show in a
plan.

## Chargebacks, end to end

Processors notify chargebacks to a webhook (application code) that invokes the chargeback handler
(`tp-<env>-fraud-chargebacks`, a Lambda function deployed with the application):

1. It finds the original payment in the ledger (`GetItem` by account and entry, or a `Query` by account
   when the processor's reference names only the payment).
2. It labels the payment's score (`label = chargeback`), so the next training export learns from it.
3. It opens a case with `opened_because = chargeback`.
4. When the processor's reason code is fraud, it blocks the card fingerprint for a year.

The handler never writes the ledger. The chargeback's money movement is payments' (a ledger entry
payments writes when the processor debits the merchant).

## Model releases

The model release job (`tp-<env>-fraud-model-release`, in CodeBuild) runs when the data platform
publishes a new model version:

1. The scorer runs the new model in shadow for a week (it scores with both, decides with the current
   one, and records the shadow score in `features`).
2. The job compares the shadow decisions with the actual ones over the week (`Query`/`Scan` on
   `scores`) and with the labels that have arrived.
3. If risk approves the comparison, the job writes the new version to
   `/tp/<env>/fraud/model-version`. Scorer tasks load it within a minute.

Rolling back is the same write with the previous version. The job is the only writer of the parameter.

## The read of payments

The scorer, the review tool and the chargeback handler are granted payments' ledger table, which fraud
learns from payments' outputs:

```hcl
module "payments" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/payments"
}

locals {
  ledger_table_arn  = module.payments.outputs.ledger_table_arn
  ledger_table_name = element(split("/", local.ledger_table_arn), 1)
}
```

and `stack.yaml` lists `<env>/payments` under `after`. What that implies:

- **Order.** `planectl apply --all` and `--affected` apply payments before fraud in each environment.
  A change to payments' stack directory makes fraud affected too (`docs/runbooks/apply.md`), so a deploy
  that changes payments plans and applies fraud after it.
- **Same environment.** The `stack` is built from `var.env`; dev's scorer can never be granted prod's
  ledger, and `H4-state-layout` refuses an `after` that names another environment.
- **The name follows the ARN.** Payments exports the table's ARN, not its name. Fraud derives the name
  from the ARN, exports it as `ledger_table`, and writes it to the config tree
  (`/tp/<env>/fraud/config/ledger-table`), where the scorer, the review tool and the chargeback handler
  read it at start. The table they query and the table they are granted therefore always agree, and a
  change to the read reaches the services on their next start, with nothing to edit in their
  deployments.
- **The output is the contract.** Fraud reads `ledger_table_arn` from payments' outputs in
  `<env>/payments/terraform.tfstate`. If that output is renamed or removed, fraud's plan fails
  ("Unsupported attribute") rather than granting nothing: a change to payments' outputs and the change
  to fraud's read of them ship in the same deploy.
- **Plan-time values.** The ARN is known when fraud plans, so fraud's plan shows the exact table each
  role is granted. A plan that changes a `ledger` policy when nobody touched fraud means payments'
  output changed.

## Access

| Role | May | On |
|---|---|---|
| `scorer` | get, query | payments' ledger (this environment's) |
| `scorer` | get, scan | `rules` |
| `scorer` | get, batch get | `blocklist` |
| `scorer` | get, query, update | `velocity` |
| `scorer` | put | `scores` |
| `scorer` | publish | `decisions` |
| `scorer` | read the parameters | `model-version`, `thresholds`, `rules-version` |
| `scorer` | read the tree (by path, and each parameter) | `config` |
| `review` | get, query, scan, put, update | `cases` |
| `review` | get | `scores` |
| `review` | get, query | payments' ledger |
| `review` | get, scan, put, update | `rules` |
| `review` | get, put, delete | `blocklist` |
| `review` | read and write the parameters | `thresholds`, `rules-version` |
| `review` | publish | `decisions` |
| `review` | read the tree | `config` |
| `chargebacks` | get, query | payments' ledger |
| `chargebacks` | put | `cases`, `blocklist` |
| `chargebacks` | get, update | `scores` |
| `chargebacks` | read the tree | `config` |
| `model_release` | read and write the parameter | `model-version` |
| `model_release` | query, scan | `scores` |

No role of fraud's writes payments' data, and no role of another service is granted fraud's tables.
Checkout learns decisions from the topic.

## Settings

Neither stack has settings (`settings: {}`). Everything that differs between dev and prod is a name,
and names come from the context; the thresholds and the model version differ too, but they are
parameter values the stack does not manage.

## Changing the stack

- **Table keys** are permanent in practice: a key change replaces the table, which prod's no-destroy
  gate refuses (ADR 0003). `scores` and `cases` are evidence in chargeback disputes and are kept.
- **A wider grant on the ledger** (a `Scan`, a write) is refused in review. A batch need (say, a
  backfill of features) asks payments for an export; it does not scan the live ledger.
- **A new reader of payments' outputs** (another output, another table) is a change to fraud's
  `main.tf` only, as long as payments already exports what fraud needs. If it does not, payments'
  change goes first, in its own deploy.
- **A change to the ledger read** (another output name, another remote read) changes the module call,
  the `after` entry and the locals together; plan both environments and read every `ledger` policy in
  the plan. Unless the change is about the table, the policies name the same table before and after.
- **Thresholds and rules are not code.** A change to a threshold is made in the review tool with two
  approvals, never as a parameter value in this repository.

## Cost and capacity

On-demand tables. `velocity` takes three updates per payment and is the busiest; `scores` one write
per payment; the ledger query is one read of up to 200 small items per payment, billed to payments'
table. `cases` and `rules` are small. The decisions topic carries one message per payment.

## History

- Fraud started as rules inside checkout's API, with the block list in checkout's own table. It moved
  out when the model arrived; the block list moved with it, and checkout kept only the hold on review.
- The scorer first read the account's history from checkout's orders table. Orders do not show refunds
  and chargebacks, which are the strongest signals, so the read moved to payments' ledger, and the
  remote read of payments' outputs became fraud's first cross-stack read.
