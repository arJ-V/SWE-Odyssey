# Runbook: identity

Last reviewed: 2026-10

For on-call of `team-identity` and for anyone changing `stacks/<env>/identity/`. What the service owns:
`docs/services/identity.md`. How applies work: `docs/runbooks/apply.md`.

## Rules

1. **Accounts is personal data and has two readers.** Only `tp-<env>-identity-api` and
   `tp-<env>-identity-entitlements` are granted `tp-<env>-identity-accounts`. A request to grant
   another role is declined; the requester subscribes to `account-events` instead and keeps the
   fields it needs. Security reviews any change to either role's `accounts` policy.
2. **Identity reads pricing, never the other way round.** The entitlements role is granted
   pricing's plans table from `module.pricing.outputs.plans_table_arn`; identity's `stack.yaml`
   lists `<env>/pricing` under `after`. The job learns the table's name from
   `/tp/<env>/identity/plans-table`, which the stack sets from `plans_table_name` on every apply. Do
   not copy a plans ARN or name into identity's code, settings or the job's deployment: a literal
   survives pricing's changes and grants (or reads) a table that may no longer be the plans table.
3. **Same environment, always.** The remote read names `${var.env}/pricing`. Dev identity reading
   prod pricing (or the reverse) is refused by `H4-state-layout` when it is written in `after`, and is
   an incident when it happens any other way.
4. **A plan you did not expect is a stop.** If identity's plan changes the `plans` policy and nobody
   changed identity, pricing's outputs changed. Find pricing's change before applying identity. If
   pricing did not change either, the state identity read is not the one pricing writes: stop and
   escalate to team-platform before any apply in that environment.
5. **Session keys rotate through the parameter.** `/tp/<env>/identity/signing-key-id` is written
   by the rotation job (role `tp-<env>-identity-key-rotation`, the only role granted `PutParameter`
   on it) only after the new public key is published. The stack ignores the value. An
   apply never rotates a key, and nobody writes the parameter by hand: a key id that verifiers do
   not know yet signs everyone out.
6. **Tables are not replaced.** The accounts table is the system of record for customers; the
   sessions table is cheap to lose but losing it signs every customer out. Prod's no-destroy gate
   refuses a replacement of either, and identity does not ask for waivers on them.
7. **Dev holds no real customer.** Dev's accounts table is filled by the test fixtures. Copying prod
   items into dev is a data incident, whatever the reason.
8. **Changes go dev, then prod, with one `main.tf`.** Settings differ in `stack.yaml`, never code.

## When you are paged

**Sign-in fails for everyone.** In order: the API's error rate, the signing key (has the parameter
just changed? does the verification endpoint serve the key id it names?), then the sessions table.
The infrastructure rarely is the cause: an empty plan of `<env>/identity` (`bin/planectl plan
<env>/identity`) rules out a grant the code no longer gives. If the plan is empty and the API's role
is denied, look for a change made outside the repository and report it to team-platform; do not fix
it outside the repository.

**Entitlements are stale after a plan change.** The job runs every hour and whenever the API records a
plan change for a member. If it runs and fails with an access error on pricing's
plans table, compare what identity's policy names with pricing's output:

```sh
bin/planectl tf <env>/identity -- state show 'module.entitlements.aws_iam_role_policy.this["plans"]'
bin/planectl tf <env>/pricing -- output plans_table_arn
```

They must name the same table. If they do not, pricing changed its table and identity was not
applied after it: apply identity (it is affected by any change to pricing's stack directory, so the
normal deploy does it).

**Sessions table growing.** The API's nightly sweep deletes expired sessions. A growing table means
the sweep is failing (application logs), not that the table needs a setting.

**A customer asks for their data to be deleted.** Application procedure: the account is closed
through the API, which publishes `closed` on `account-events`; every service holding a copy removes
it. Nobody deletes items from the accounts table by hand.

## Changes and who approves them

| Change | Approved by | Note |
|---|---|---|
| New table, topic, parameter | team-identity | plan both environments in the review |
| Any change to the `accounts` policies of either role | team-identity and security | rule 1 |
| New read of pricing's outputs | team-identity; team-pricing if pricing needs a new output | rule 2 |
| Dropping the remote read | team-identity | remove the module call and the `after` entry together |
| Table key or name change | team-identity and security | rule 6 |

## Reading the stack

```sh
bin/planectl list | grep identity                    # dev/identity and prod/identity, after pricing
bin/planectl plan prod/identity                      # first line: the state object it uses
bin/planectl tf prod/identity -- state list          # everything the stack manages
bin/planectl tf prod/identity -- output              # what applications read at deploy time
```

`bin/planectl verify` checks that the remote read is listed under `after`, that `after` names a stack
of the same environment, and that nothing forms a cycle (`H4-state-layout`).

## Before you apply identity in prod

- The same change was applied to dev first, and dev's sign-in tests passed after it.
- The plan was read by a second person when it touches either role's `accounts` policy, the
  `tokens` policy or the key rotation role. Security reads those plans too.
- The plan does not touch the `plans` policy unless your change is about it. If it does, pricing's
  output changed: confirm pricing's change was applied to the same environment, from the same
  repository commit, before you apply identity.
- No key rotation is in progress (the rotation job's last run finished): a change to the rotation role
  in the middle of a rotation leaves both keys published and none written.

## Escalation

| Situation | Who next |
|---|---|
| Sign-in down | team-identity lead, then the incident commander (tier 1) |
| Suspected key leak | security on-call first; then run the rotation job on demand |
| Entitlements wrong for many members | team-identity; team-pricing if the plan data is wrong |
| Identity granted another environment's table | team-platform, as a state layout incident |
| Personal data in dev | security on-call; the copy is removed before anything else |

## Dev

Dev's identity issues real tokens signed with dev's own key, which no prod verifier accepts. Its
accounts are test fixtures created by the API's test suite; they are deleted and recreated freely.
Nothing in dev may be pointed at prod: not the pricing read (the remote read names `${var.env}`),
not the verification endpoint, not the parameter.

## What this service does not have

- No bucket and no queue.
- No staging stack (`catalog/services.yaml`).
- No index on the accounts table: the table module has no index input. E-mail lookups go through the
  `email_hash` item the API keeps per address, not through an index.
