# Runbook: fraud

Last reviewed: 2026-11

For on-call of `team-risk` and for anyone changing `stacks/<env>/fraud/`. What the service owns:
`docs/services/fraud.md`. How applies work: `docs/runbooks/apply.md`.

## Rules

1. **Fraud reads the ledger and never writes it.** The scorer, the review tool and the chargeback
   handler are granted `dynamodb:GetItem` and `dynamodb:Query` on payments' ledger table, and nothing
   else of payments'. A request for a write, a `Scan` or a grant on payments' statements is declined;
   the requester asks payments for an export or an event.
2. **The ledger's ARN comes from payments' outputs.** Every grant on the ledger names
   `local.ledger_table_arn`, which is `module.payments.outputs.ledger_table_arn`; fraud's `stack.yaml`
   lists `<env>/payments` under `after`. Do not copy a ledger ARN or name into fraud's code or
   settings: a literal survives a change to payments and grants a table payments no longer exports.
3. **Same environment, always.** The remote read names `${var.env}/payments`. A dev role granted
   prod's ledger is a data incident, and `H4-state-layout` refuses the `after` entry that would allow
   it.
4. **The roles that read the ledger keep reading it.** A change anywhere (in fraud, in payments, in
   how the ledger is exported) is planned for fraud too, and fraud's plan must still grant the scorer,
   the review tool and the chargeback handler the ledger table of their environment. A plan that
   removes a `ledger` statement, or points it at another table, is a stop (below).
5. **Thresholds, rules and the model version are not deployed.** They are parameter values and table
   items written by the review tool and the model release job (`docs/services/fraud.md`). The stack
   creates the parameters and ignores their values; nobody writes them by hand, and nobody puts a
   threshold in `stack.yaml`.
6. **Evidence is kept.** `scores` and `cases` are evidence in chargeback disputes for up to 18 months
   after the payment. Prod's no-destroy gate refuses a replacement of either, and fraud does not ask
   for waivers on them.
7. **Changes go dev, then prod, with one `main.tf`.** Settings differ in `stack.yaml`, never code.

## When you are paged

**Scorer timeouts (checkout holding many orders for review).** In order: the scorer's latency by step
(block list, velocity, ledger query, model), then the tables' throttling. The ledger query is the
usual suspect: it is billed to payments' table, and a hot account with a very long history makes it
slow. The query is bounded (200 items); if the step is slow for every account, it is the table, and
payments' on-call is paged with you.

**The scorer is denied on the ledger.** Compare what fraud's policy names with what payments exports:

```sh
bin/planectl tf <env>/fraud -- state show 'module.scorer.aws_iam_role_policy.this["ledger"]'
bin/planectl tf <env>/payments -- output ledger_table_arn
bin/planectl plan <env>/fraud
```

The policy must name the table payments exports. If the plan of `<env>/fraud` is not empty, fraud was
not applied after a change to payments: apply fraud (it is affected by any change to payments' stack
directory, so the normal deploy does it). If the plan fails because payments no longer exports
`ledger_table_arn`, the change that removed the output did not move fraud's read: that change is
unfinished, and its author finishes it before anything else is applied in that environment. Never
grant the scorer the table by hand.

**Declines spike.** In order: a rule enabled in the last hour (`rules` items by `changed_at`), a
threshold change (the parameter's history), a model version change (the parameter's history), then a
real attack (velocity counters by subject). Disabling a rule or rolling back the model is done in the
review tool and the model release job, not in this repository.

**Chargeback handler failures.** The handler retries for a day (Lambda's asynchronous retries). A
failure to find the payment in the ledger usually means the processor's reference is malformed; the
handler opens the case anyway, marked `payment_unknown`, and an analyst links it by hand.

## Changes and who approves them

| Change | Approved by | Note |
|---|---|---|
| New table, topic, parameter | team-risk | plan both environments in the review |
| A change to a `ledger` policy | team-risk and team-payments | rule 1 |
| A change to the remote read or its `after` entry | team-risk; team-payments if payments' outputs change | rules 2 and 4 |
| A change to the review role's `rules` policy | team-risk lead | rules decide declines |
| Table key or name change | team-risk and security | rule 6 |

## Reading the stack

```sh
bin/planectl list | grep fraud                       # dev/fraud and prod/fraud, after payments
bin/planectl plan prod/fraud                         # first line: the state object it uses
bin/planectl tf prod/fraud -- state list             # everything the stack manages
bin/planectl tf prod/fraud -- output                 # ledger_table: the table the scorer is configured with
aws ssm get-parameters-by-path --path /tp/prod/fraud/config   # what fraud's services load at start
```

`bin/planectl verify` checks that the remote read is listed under `after`, that `after` names a stack
of the same environment, and that nothing forms a cycle (`H4-state-layout`).

## Before you apply fraud in prod

- The same change was applied to dev first, and dev's scoring tests passed after it (checkout's test
  suite sends a payment of each decision through the dev scorer).
- The plan does not touch a `ledger` policy unless your change is about it. If it does, read the
  table it names: it must be prod's ledger, the one prod payments exports.
- The plan was read by a second person when it touches the review role's `rules` policy or any
  policy on `blocklist`.
- No model release is in its comparison step: a change to the model release role in the middle of a
  comparison stops the job without a result.

## Escalation

| Situation | Who next |
|---|---|
| Scoring down (checkout holds every order) | team-risk lead, then the incident commander (tier 1) |
| Ledger query slow or throttled | team-payments on-call, with team-risk |
| A role granted another environment's ledger | team-platform, as a state layout incident; security |
| Rules or thresholds changed without approval | team-risk lead and security |
| Personal data (cases, block list) in dev | security on-call; the copy is removed first |

## Dev

Dev's scorer runs the current prod model version against dev's tables, which the checkout test
suite fills. Dev's ledger is dev payments' ledger; its accounts are test fixtures. Rules and
thresholds in dev are copies an analyst made for testing and drift freely. Nothing in dev may read
prod: not the ledger (the remote read names `${var.env}`), not the block list, not the parameters.

## What this service does not have

- No bucket and no queue. Chargebacks arrive through a webhook into the handler, not through a queue
  in this repository.
- No staging stack (`catalog/services.yaml`).
- No index on any table: the table module has no index input. Cases by account are found through the
  review tool's search, which reads `scores` by payment and the ledger by account.
