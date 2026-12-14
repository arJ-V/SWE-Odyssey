# Runbook: pricing

Last reviewed: 2026-10

For on-call of `team-pricing` and for anyone changing `stacks/<env>/pricing/`. What the service owns
and who reads it: `docs/services/pricing.md`. How applies work: `docs/runbooks/apply.md`.

## Rules

1. **Pricing's outputs are an interface.** identity and checkout build IAM grants from them at plan
   time, and identity also publishes the plans table's name from them for its entitlements job. Never
   rename or remove an output in the same change that stops producing it: add the new output, move
   every reader (`grep -rn 'module.pricing.outputs' stacks/`), and remove the old output in a
   later change, after every reader has been applied in both environments.
2. **Dev first, then prod, with the same `main.tf`.** The two stacks share one `main.tf`; a value that
   must differ goes into `settings` in `stack.yaml` (ADR 0004). A change that edits only prod's
   `main.tf` is refused in review, because the next change copied from dev undoes it.
3. **An apply never sets a price.** Prices, plans and promotions are items, written by the importer
   and by merchandising's promotion editor. Nothing in this repository writes items, and no apply,
   migration or deploy component may be used to correct a price. A wrong price is fixed by a
   corrected import (or a new promotion version), which leaves an explanation behind.
4. **The rule-set parameter belongs to the release job.** The stack creates
   `/tp/<env>/pricing/rules-version` and ignores its value. Rolling a rule set back is a release-job
   run with the previous version, not an apply, and not a change to the stack.
5. **Table keys do not change in place.** A key change replaces the table; prod's no-destroy gate
   refuses it, and no waiver is granted for pricing's tables (they are the history every quote is
   explained from). A new key is a new table alongside, backfilled by the importer, readers moved,
   old table removed later.
6. **Grants stay narrow.** Each role is granted the actions it uses on the tables it uses. A new
   consumer of a pricing table is granted read actions in its own stack, from pricing's outputs; it is
   never given one of pricing's roles. The policy gate refuses wildcards on `*` (`IAM-001`), but a
   role that can write a table it should only read passes the gate; the review is what stops it.
7. **One environment's pricing per reader.** Readers name `${var.env}/pricing`. A reader in one
   environment that is granted another environment's tables is an incident, even in dev.
8. **The state object is pricing's own.** `<env>/pricing/terraform.tfstate` is written only by
   pricing's applies and by migrations (ADR 0006). Identity and checkout trust its outputs; a stack
   definition that points any other stack at that key, or pricing at any other key, is refused in
   review whatever the gate says.

## When you are paged

**Quotes disagree with the price list.** Pricing's data, not its infrastructure: compare the item in
`tp-<env>-pricing-prices` with the import that wrote it (`list_id`). The usual causes are an import
whose `effective_from` is in the wrong time zone and a promotion version that went live early. Fix
with a corrected import or promotion version. Do not edit items by hand; if you must stop a price
from being quoted at once, end the promotion or import the previous list with an earlier
`effective_from`.

**The importer cannot write.** Check the role first: `bin/planectl tf <env>/pricing -- state show
'module.importer.aws_iam_role_policy.this["lists"]'` shows the policy the stack applied. If the plan
of `<env>/pricing` is empty and the policy is what the code says, the problem is not the grant.

**Checkout or identity cannot read a pricing table.** Their grants are in their own stacks, built
from pricing's outputs. Plan the reader (`bin/planectl plan <env>/checkout`); a plan that changes the
reader's `pricing` or `plans` policy means pricing's outputs differ from what the reader last
applied with. Apply the reader (pricing's own change should already have made it affected, see
`docs/runbooks/apply.md`), and find out why its last deploy did not.

**The price-change topic stopped delivering.** Pricing does not own any subscription. Check the
subscriber's stack; pricing's side is only `sns:Publish` from the importer and campaigns roles.

**A plan of pricing shows changes nobody made.** Read the plan before anything else. A table, topic
or role that would be replaced means the code moved away from what runs; stop and find the change.
Do not apply a plan you cannot explain line by line, in any environment.

## Changes and who approves them

| Change | Approved by | Note |
|---|---|---|
| New table, topic, parameter or role | team-pricing | plan both environments in the review |
| New output | team-pricing | free; readers adopt it when they need it |
| Removing or renaming an output | team-pricing and each reader's team | rule 1 |
| New grant to a pricing table in another stack | team-pricing | read actions only; through outputs |
| Table key or name change | team-pricing and finance | rule 5; plan shows the replacement |
| Anything in prod outside a deploy | nobody | not done |

## Reading the stack

```sh
bin/planectl list | grep pricing                     # both stacks, their state keys and order
bin/planectl plan prod/pricing                       # first line: the state object it uses
bin/planectl tf prod/pricing -- output               # what identity and checkout read
bin/planectl tf prod/pricing -- state list           # everything the stack manages
grep -rn 'module.pricing.outputs' stacks/            # every reader of pricing's outputs
```

`bin/planectl verify` before and after any change to the stack, its readers or the catalog entry.
`verify --all` plans every stack, readers included, which is how a broken output shows up before an
apply does.

## Before you apply pricing in prod

- The same change has been applied to dev, and dev's identity and checkout plans were empty after it
  (or showed exactly the grant change you meant).
- Prod's plan of pricing has been read by a second person when it changes a table, a role or an
  output. A plan that replaces anything stops the change: the gate refuses it, and you should not
  want a waiver for it.
- If the change adds or changes an output a reader uses, the readers' plans are part of the review.
  `planectl apply --affected` applies them after pricing in the same deploy.
- No import is running (`price-lists` has no item in `loading`): an apply that changes the importer's
  role during an import can fail the import half way. It is safe to re-run, but it pages merchandising.

## Escalation

| Situation | Who next |
|---|---|
| Prices wrong for customers | team-pricing lead, then merchandising's on-call |
| Checkout cannot quote | team-commerce on-call, together with team-pricing |
| Members' benefits wrong | team-identity on-call (entitlements), team-pricing for the plan data |
| A stack reads another environment's pricing | team-platform, as a state layout incident |
| A plan shows a replacement in prod | stop; team-platform before anyone writes a waiver |

## What this service does not have

- No queue: nothing in pricing consumes messages. Readers of price changes own their queues.
- No bucket: imports are read from merchandising's systems; pricing stores no files.
- No staging stack: pricing runs in dev and prod (`catalog/services.yaml`).
- No time-to-live on tables: the table module has no such input, and superseded prices are history,
  not garbage.
