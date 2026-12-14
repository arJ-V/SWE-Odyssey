# Runbook: reconciliation

Last reviewed: 2026-11

For on-call of `team-finance` (reconciliation rotation) and for anyone changing
`stacks/<env>/reconciliation/`. What the service owns: `docs/services/reconciliation.md`. How applies
work: `docs/runbooks/apply.md`.

## Rules

1. **Reconciliation reads payments' data and never writes it.** The matcher and the reviewer are
   granted get and query on payments' ledger table, and get (the matcher also list) on payments'
   statements bucket. Nothing more of payments'. A break that needs the ledger corrected is published
   as `correction-needed`; payments corrects its ledger itself.
2. **What it reads comes from payments' outputs.** Every grant on the ledger names
   `local.ledger_table_arn` (`module.payments.outputs.ledger_table_arn`), every grant on the statements
   names `local.statements_bucket_arn` (from `module.payments.outputs.statements_bucket`);
   `stack.yaml` lists `<env>/payments` under `after`. No ledger ARN, table name or bucket name is
   written into reconciliation's code or settings.
3. **Same environment, always.** Prod's matcher reads prod's ledger and prod's statements. A dev role
   granted a prod store, or the reverse, is a data incident.
4. **The readers keep reading.** Any change that touches the ledger, the statements or how payments
   exports them (in payments, in reconciliation or in a shared module) is planned for reconciliation
   too, and after it the matcher and the reviewer can still read the ledger table and the statements
   of their environment. That includes what reading needs beyond the grant: if the statements'
   encryption changes, the readers' right to decrypt changes with it. A plan that drops a `payments`
   statement or points it elsewhere is a stop (below).
5. **The record is kept.** Nothing deletes from the reports bucket: no role is granted
   `s3:DeleteObject`, prod is versioned, and its expiry is ten years. `runs` and `breaks` are not
   replaced; prod's no-destroy gate refuses it and reconciliation does not ask for waivers on them.
6. **Tolerances are approved, not deployed.** `/tp/<env>/reconciliation/tolerances` is written by the
   release job (`tp-<env>-reconciliation-release`, its only writer) after finance's controller
   approves a tolerance set. The stack ignores the value; nobody writes it by hand.
7. **Changes go dev, then prod, with one `main.tf`.** Settings differ in `stack.yaml`, never code.

## When you are paged

**The run did not finish (no `finished` event by 08:00 UTC).** In order: the run's item in `runs`
(`state`, `started_at`), the matcher's task logs, then its access. An access error on payments' ledger
or statements is a grant that no longer matches what payments exports:

```sh
bin/planectl tf <env>/reconciliation -- state show 'module.matcher.aws_iam_role_policy.this["payments"]'
bin/planectl tf <env>/payments -- output
bin/planectl plan <env>/reconciliation
```

The policy must name the table in `ledger_table_arn` and the bucket in `statements_bucket`. If the
plan of `<env>/reconciliation` is not empty, reconciliation was not applied after a change to
payments: apply it (it is affected by any change to payments' stack directory, so the normal deploy
does it). If the plan fails because payments no longer exports an output reconciliation reads, the
change that removed it is unfinished: its author moves reconciliation's read before anything else is
applied in that environment. If the plan is empty and the matcher is still denied on statements'
objects, look at the objects' encryption: a key the matcher may not decrypt with denies the read with
an access error that looks like a missing grant. Report it to the team that changed the encryption;
do not grant anything by hand.

**Many breaks of one kind.** `missing-line` for a whole processor: the settlement file did not arrive or
did not parse (the importer's report; the file is kept under `settlement-files/`). `amount` for many
lines: a fee change at the processor, or a tolerance set that does not cover it (finance decides; a new
set goes through the release job). `statement-balance` for many merchants: a statement run of payments
that used a different cut-off; payments' on-call with you.

**The close job refuses to close.** It lists the open breaks. Closing with open breaks needs finance's
controller as approver; on-call does not close a period.

**A processor disputes a settlement line.** The file as received is under
`settlement-files/<processor>/<date>/` and is the evidence. It is never edited; a corrected file from
the processor is a new file, imported as such.

## Changes and who approves them

| Change | Approved by | Note |
|---|---|---|
| New table, topic, parameter | team-finance | plan both environments in the review |
| A change to a `payments` policy (ledger or statements) | team-finance and team-payments | rules 1 and 4 |
| A change to the remote read or its `after` entry | team-finance; team-payments if payments' outputs change | rule 2 |
| Reports bucket expiry or versioning | finance's controller | rule 5 |
| Table key or name change | team-finance and security | rule 5 |
| A grant to delete in `reports` | not given | rule 5 |

## Reading the stack

```sh
bin/planectl list | grep reconciliation              # dev/ and prod/reconciliation, after payments
bin/planectl plan prod/reconciliation                # first line: the state object it uses
bin/planectl tf prod/reconciliation -- state list    # everything the stack manages
bin/planectl tf prod/reconciliation -- output        # ledger_table, statements_bucket: what the matcher reads
```

`bin/planectl verify` checks that the remote read is listed under `after`, that `after` names a stack
of the same environment, and that nothing forms a cycle (`H4-state-layout`).

## Before you apply reconciliation in prod

- The same change was applied to dev first, and a dev run finished after it (the matcher can be started
  by hand in dev: it reads dev's ledger and dev's statements).
- The plan does not touch the `payments` policies unless your change is about them. If it does, read
  the table and bucket they name: prod payments' ledger and statements, as prod payments exports them.
- No run is in progress (`runs` items in `running`), and it is not the close window (the first three
  working days of the month) unless the change is the fix for the close.
- The plan does not change the reports bucket's versioning or expiry unless the controller approved it.

## Escalation

| Situation | Who next |
|---|---|
| No run finished, close window | team-finance lead, then the incident commander (tier 1) |
| Matcher denied on payments' data | team-payments on-call with team-finance; team-platform if the plan is empty |
| A role granted another environment's store | team-platform, as a state layout incident; security |
| Processor file missing for two days | finance's processor contacts |
| Close pack or settlement file missing from `reports` | security, then team-platform: nothing may delete there |

## Dev

Dev's runs reconcile dev's ledger against settlement files the test suite generates from the same
ledger, with breaks planted by the suite. Dev's statements are dev payments' statements. Dev keeps
reports for 30 days, unversioned. Nothing in dev reads prod: not the ledger, not the statements, not a
processor's real file.

## What this service does not have

- No queue. Runs are scheduled; breaks for payments go out on the topic.
- No staging stack (`catalog/services.yaml`).
- No write on any of payments' stores, and no read of payments' events queue.
